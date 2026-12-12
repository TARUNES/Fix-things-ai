"""Gemini Live API (native audio) through the google-genai SDK.

The SDK is imported lazily so the app, tests and offline demo run without it.
"""
from __future__ import annotations

import asyncio
import dataclasses
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from .live import (
    AudioOut,
    GoAway,
    InputText,
    Interrupted,
    LiveEvent,
    OutputText,
    ResumptionHandle,
    ToolCall,
    TurnComplete,
    Usage,
)


def _get(settings: Any, name: str, default: Any = None) -> Any:
    if isinstance(settings, dict):
        return settings.get(name, default)
    return getattr(settings, name, default)


def _types():
    try:
        from google.genai import types  # noqa: PLC0415
    except ImportError as exc:  # pragma: no cover - depends on install
        raise RuntimeError("google-genai is not installed; run pip install -r "
                           "requirements.txt or use LIVE_BACKEND=fake") from exc
    return types


def build_live_config(settings: Any, system_instruction: str, tool_specs: list[dict],
                      resumption_handle: str | None = None):
    types = _types()
    start = (types.StartSensitivity.START_SENSITIVITY_HIGH
             if _get(settings, "vad_start_sensitivity", "high") == "high"
             else types.StartSensitivity.START_SENSITIVITY_LOW)
    end = (types.EndSensitivity.END_SENSITIVITY_HIGH
           if _get(settings, "vad_end_sensitivity", "low") == "high"
           else types.EndSensitivity.END_SENSITIVITY_LOW)
    speech = types.SpeechConfig(
        voice_config=types.VoiceConfig(
            prebuilt_voice_config=types.PrebuiltVoiceConfig(
                voice_name=_get(settings, "live_voice", "Puck"))
        ),
    )
    hint = _get(settings, "live_language_hint", "")
    if hint:  # empty lets the model code-switch freely (Tanglish, Hinglish ...)
        speech.language_code = hint
    return types.LiveConnectConfig(
        response_modalities=[types.Modality.AUDIO],
        system_instruction=system_instruction,
        tools=[types.Tool(function_declarations=[
            types.FunctionDeclaration(**spec) for spec in tool_specs])],
        speech_config=speech,
        input_audio_transcription=types.AudioTranscriptionConfig(),
        output_audio_transcription=types.AudioTranscriptionConfig(),
        realtime_input_config=types.RealtimeInputConfig(
            automatic_activity_detection=types.AutomaticActivityDetection(
                disabled=False,
                start_of_speech_sensitivity=start,
                end_of_speech_sensitivity=end,
                prefix_padding_ms=int(_get(settings, "vad_prefix_padding_ms", 120)),
                silence_duration_ms=int(_get(settings, "vad_silence_ms", 700)),
            ),
            activity_handling=types.ActivityHandling.START_OF_ACTIVITY_INTERRUPTS,
        ),
        # Native-audio models think by default, which adds seconds before every
        # tool call and reply. Our tools do the reasoning; budget 0 turns it off.
        thinking_config=types.ThinkingConfig(
            thinking_budget=int(_get(settings, "live_thinking_budget", 0))),
        session_resumption=types.SessionResumptionConfig(handle=resumption_handle),
        context_window_compression=types.ContextWindowCompressionConfig(
            sliding_window=types.SlidingWindow()
        ),
    )


def translate(msg: Any) -> list[LiveEvent]:
    """Convert one SDK server message into backend-neutral events."""
    out: list[LiveEvent] = []
    sc = getattr(msg, "server_content", None)
    if sc is not None:
        if getattr(sc, "interrupted", False):
            out.append(Interrupted())
        it = getattr(sc, "input_transcription", None)
        if it is not None and getattr(it, "text", None):
            out.append(InputText(it.text))
        ot = getattr(sc, "output_transcription", None)
        if ot is not None and getattr(ot, "text", None):
            out.append(OutputText(ot.text))
        turn = getattr(sc, "model_turn", None)
        if turn is not None:
            for part in getattr(turn, "parts", None) or []:
                inline = getattr(part, "inline_data", None)
                if inline is not None and getattr(inline, "data", None):
                    out.append(AudioOut(inline.data))
        if getattr(sc, "turn_complete", False):
            out.append(TurnComplete())
    tc = getattr(msg, "tool_call", None)
    if tc is not None:
        for fc in getattr(tc, "function_calls", None) or []:
            out.append(ToolCall(getattr(fc, "id", "") or "", getattr(fc, "name", "") or "",
                                dict(getattr(fc, "args", None) or {})))
    upd = getattr(msg, "session_resumption_update", None)
    if upd is not None and getattr(upd, "new_handle", None):
        out.append(ResumptionHandle(upd.new_handle))
    go_away = getattr(msg, "go_away", None)
    if go_away is not None:
        out.append(GoAway())
    usage = getattr(msg, "usage_metadata", None)
    if usage is not None:
        out.append(Usage(getattr(usage, "prompt_token_count", 0) or 0,
                         getattr(usage, "response_token_count", 0) or 0))
    return out


def describe_live_error(exc: BaseException) -> str:
    """A readable reason for a failed Live connection (status + server message)."""
    parts = [type(exc).__name__]
    response = getattr(exc, "response", None)
    status = getattr(response, "status_code", None) or getattr(exc, "code", None)
    if status:
        parts.append(f"HTTP {status}")
        body = getattr(response, "body", b"") or b""
        if body:
            parts.append(body.decode("utf-8", "replace")[:300])
    message = str(exc)
    if message and message not in " ".join(parts):
        parts.append(message[:300])
    return ": ".join(parts)


class GenAILiveSession:
    def __init__(self, session: Any) -> None:
        self._s = session

    async def send_audio(self, pcm16k: bytes) -> None:
        types = _types()
        await self._s.send_realtime_input(
            audio=types.Blob(data=pcm16k, mime_type="audio/pcm;rate=16000"))

    async def send_text(self, text: str) -> None:
        await self._s.send_realtime_input(text=text)

    async def send_tool_response(self, call_id: str, name: str, response: dict) -> None:
        types = _types()
        await self._s.send_tool_response(
            function_responses=[types.FunctionResponse(id=call_id, name=name, response=response)])

    async def events(self) -> AsyncIterator[LiveEvent]:
        idle = 0
        while True:
            got_any = False
            async for msg in self._s.receive():  # receive() ends after each model turn
                got_any = True
                for ev in translate(msg):
                    yield ev
            if got_any:
                idle = 0
            else:
                idle += 1
                if idle > 20:  # connection closed without raising
                    raise ConnectionError("live session closed")
                await asyncio.sleep(0.05)


class GenAILiveBackend:
    name = "genai"

    def __init__(self, settings: Any, model: str | None = None) -> None:
        self._s = settings
        self.model = model or (settings.live_models()[0] if hasattr(settings, "live_models")
                               else _get(settings, "live_model"))
        self._client = None

    def _client_or_create(self):
        if self._client is None:
            try:
                from google import genai  # noqa: PLC0415
            except ImportError as exc:  # pragma: no cover
                raise RuntimeError("google-genai is not installed") from exc
            types = _types()
            version = (self._s.resolved_live_api_version()
                       if hasattr(self._s, "resolved_live_api_version")
                       else _get(self._s, "live_api_version", "v1beta"))
            self._client = genai.Client(
                api_key=_get(self._s, "gemini_api_key"),
                http_options=types.HttpOptions(api_version=version or "v1beta"))
        return self._client

    @asynccontextmanager
    async def connect(self, system_instruction: str, tools: list[dict],
                      resumption_handle: str | None = None, options: dict | None = None):
        settings = self._s
        if options:
            if dataclasses.is_dataclass(settings):
                fields = {f.name for f in dataclasses.fields(settings)}
                settings = dataclasses.replace(
                    settings, **{k: v for k, v in options.items() if k in fields})
            else:
                settings = {**dict(settings), **options}
        config = build_live_config(settings, system_instruction, tools, resumption_handle)
        client = self._client_or_create()
        async with client.aio.live.connect(model=self.model, config=config) as sess:
            yield GenAILiveSession(sess)
