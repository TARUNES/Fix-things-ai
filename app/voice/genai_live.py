"""Gemini Live API (native audio) through Vertex AI using the google-genai SDK."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from google.genai import types

from app.config import Settings
from app.voice.live import (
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

log = logging.getLogger("fixthings.genai_live")


def build_live_config(
    settings: Settings, system_instruction: str, tool_specs: list[dict],
    resumption_handle: str | None = None,
) -> types.LiveConnectConfig:
    start = (types.StartSensitivity.START_SENSITIVITY_HIGH
             if settings.vad_start_sensitivity == "high"
             else types.StartSensitivity.START_SENSITIVITY_LOW)
    end = (types.EndSensitivity.END_SENSITIVITY_HIGH
           if settings.vad_end_sensitivity == "high"
           else types.EndSensitivity.END_SENSITIVITY_LOW)
    speech = types.SpeechConfig(
        voice_config=types.VoiceConfig(
            prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=settings.live_voice)
        ),
    )
    if settings.live_language_hint:
        speech.language_code = settings.live_language_hint
    return types.LiveConnectConfig(
        response_modalities=[types.Modality.AUDIO],
        system_instruction=system_instruction,
        tools=[types.Tool(function_declarations=[types.FunctionDeclaration(**s) for s in tool_specs])],
        speech_config=speech,
        input_audio_transcription=types.AudioTranscriptionConfig(),
        output_audio_transcription=types.AudioTranscriptionConfig(),
        realtime_input_config=types.RealtimeInputConfig(
            automatic_activity_detection=types.AutomaticActivityDetection(
                disabled=False,
                start_of_speech_sensitivity=start,
                end_of_speech_sensitivity=end,
                prefix_padding_ms=settings.vad_prefix_padding_ms,
                silence_duration_ms=settings.vad_silence_ms,
            ),
            activity_handling=types.ActivityHandling.START_OF_ACTIVITY_INTERRUPTS,
        ),
        session_resumption=types.SessionResumptionConfig(handle=resumption_handle),
        context_window_compression=types.ContextWindowCompressionConfig(
            sliding_window=types.SlidingWindow()
        ),
    )


def translate(msg) -> list[LiveEvent]:
    """Convert one SDK server message into backend-neutral events."""
    out: list[LiveEvent] = []
    sc = getattr(msg, "server_content", None)
    if sc is not None:
        if getattr(sc, "interrupted", False):
            out.append(Interrupted())
        it = getattr(sc, "input_transcription", None)
        if it is not None and it.text:
            out.append(InputText(it.text))
        ot = getattr(sc, "output_transcription", None)
        if ot is not None and ot.text:
            out.append(OutputText(ot.text))
        turn = getattr(sc, "model_turn", None)
        if turn is not None:
            for part in turn.parts or []:
                inline = getattr(part, "inline_data", None)
                if inline is not None and inline.data:
                    out.append(AudioOut(inline.data))
        if getattr(sc, "turn_complete", False):
            out.append(TurnComplete())
    tc = getattr(msg, "tool_call", None)
    if tc is not None:
        for fc in tc.function_calls or []:
            out.append(ToolCall(fc.id or "", fc.name or "", dict(fc.args or {})))
    upd = getattr(msg, "session_resumption_update", None)
    if upd is not None and getattr(upd, "new_handle", None):
        out.append(ResumptionHandle(upd.new_handle))
    if getattr(msg, "go_away", None) is not None:
        out.append(GoAway())
    usage = getattr(msg, "usage_metadata", None)
    if usage is not None:
        out.append(Usage(usage.prompt_token_count or 0, usage.response_token_count or 0))
    return out


class GenAILiveSession:
    def __init__(self, session) -> None:
        self._s = session

    async def send_audio(self, pcm16k: bytes) -> None:
        await self._s.send_realtime_input(
            audio=types.Blob(data=pcm16k, mime_type="audio/pcm;rate=16000"))

    async def send_text(self, text: str) -> None:
        await self._s.send_realtime_input(text=text)

    async def send_tool_response(self, call_id: str, name: str, response: dict) -> None:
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
    def __init__(self, settings: Settings) -> None:
        from app.genai_client import live_api_version, live_model, make_client

        self._s = settings
        self._model = live_model(settings)
        self._client = make_client(settings, location=settings.live_location,
                                   api_version=live_api_version(settings))

    @asynccontextmanager
    async def connect(self, system_instruction: str, tools: list[dict],
                      resumption_handle: str | None = None, options: dict | None = None):
        # options: per-call agent settings from the console (voice, language, VAD).
        settings = self._s.model_copy(update=options) if options else self._s
        config = build_live_config(settings, system_instruction, tools, resumption_handle)
        async with self._client.aio.live.connect(model=self._model, config=config) as sess:
            yield GenAILiveSession(sess)
