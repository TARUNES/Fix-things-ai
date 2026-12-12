"""Backend-neutral Live API contract. The call controller only sees these types."""
from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from typing import Protocol, Union


@dataclass
class AudioOut:
    data: bytes  # 16-bit PCM, 24 kHz mono


@dataclass
class InputText:
    text: str  # incremental transcription of the operator


@dataclass
class OutputText:
    text: str  # incremental transcription of the agent


@dataclass
class ToolCall:
    id: str
    name: str
    args: dict = field(default_factory=dict)


@dataclass
class Interrupted:
    pass


@dataclass
class TurnComplete:
    pass


@dataclass
class ResumptionHandle:
    handle: str


@dataclass
class GoAway:
    seconds: float = 0.0


@dataclass
class Usage:
    tokens_in: int = 0
    tokens_out: int = 0


LiveEvent = Union[AudioOut, InputText, OutputText, ToolCall, Interrupted, TurnComplete,
                  ResumptionHandle, GoAway, Usage]


class LiveSession(Protocol):
    async def send_audio(self, pcm16k: bytes) -> None: ...
    async def send_text(self, text: str) -> None: ...
    async def send_tool_response(self, call_id: str, name: str, response: dict) -> None: ...
    def events(self) -> AsyncIterator[LiveEvent]: ...


class LiveBackend(Protocol):
    name: str

    def connect(
        self, system_instruction: str, tools: list[dict], resumption_handle: str | None = None,
        options: dict | None = None,
    ) -> AbstractAsyncContextManager[LiveSession]: ...
