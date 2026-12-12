"""Environment configuration in one place.

No secret is ever logged.  Gemini is optional: every feature has a deterministic
offline fallback so tests, demos and air-gapped plants keep working.
"""
from __future__ import annotations

import os
from dataclasses import dataclass

try:
    from dotenv import load_dotenv
    if os.environ.get("SHOPFLOOR_DISABLE_DOTENV") != "1":
        load_dotenv(override=False)
except Exception:
    pass

DEV_SESSION_SECRET = "dev-only-shopfloor-secret-change-me"

# Gemini Live model ids differ per endpoint; verify with scripts/live_smoke.py.
LIVE_MODEL_DEFAULTS = (
    "gemini-2.5-flash-native-audio-preview-12-2025",
    "gemini-2.5-flash-native-audio-preview-09-2025",
    "gemini-live-2.5-flash-preview",
    "gemini-2.0-flash-live-001",
)


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


def _float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def _bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


@dataclass(frozen=True)
class Settings:
    app_env: str = _env("APP_ENV", "local")
    plant_id: str = _env("PLANT_ID", "HOSUR")
    plant_name: str = _env("PLANT_NAME", "Hosur Plant")
    session_secret: str = _env("SESSION_SECRET", "") or DEV_SESSION_SECRET
    gemini_api_key: str = _env("GEMINI_API_KEY", "")
    gemini_model: str = _env("GEMINI_MODEL", "gemini-3.1-flash-lite")
    gemini_embed_model: str = _env("GEMINI_EMBED_MODEL", "gemini-embedding-001")
    gemini_embed_dim: int = _int("GEMINI_EMBED_DIM", 768)
    gemini_timeout_s: float = _float("GEMINI_TIMEOUT_S", 20.0)
    gemini_max_retries: int = _int("GEMINI_MAX_RETRIES", 2)
    # --- Gemini Live (real-time voice) ---------------------------------------
    live_backend: str = _env("LIVE_BACKEND", "fake").strip().lower() or "fake"
    live_model: str = _env("LIVE_MODEL", "")
    live_api_version: str = _env("LIVE_API_VERSION", "")
    live_voice: str = _env("LIVE_VOICE", "Puck")
    live_language_hint: str = _env("LIVE_LANGUAGE_HINT", "")
    # 0 disables model "thinking" (seconds of silence before each tool call).
    live_thinking_budget: int = _int("LIVE_THINKING_BUDGET", 0)
    vad_start_sensitivity: str = _env("VAD_START_SENSITIVITY", "high")
    vad_end_sensitivity: str = _env("VAD_END_SENSITIVITY", "low")
    vad_prefix_padding_ms: int = _int("VAD_PREFIX_PADDING_MS", 120)
    vad_silence_ms: int = _int("VAD_SILENCE_MS", 700)
    max_session_seconds: int = _int("MAX_SESSION_SECONDS", 300)
    max_concurrent_calls: int = _int("MAX_CONCURRENT_CALLS", 20)
    ws_token_seconds: int = _int("WS_TOKEN_SECONDS", 120)
    chat_enabled: bool = _bool("CHAT_ENABLED", True)
    call_enabled: bool = _bool("CALL_ENABLED", True)
    # --- retrieval / dialog ---------------------------------------------------
    confidence_threshold: float = _float("CONFIDENCE_THRESHOLD", 0.6)
    retrieval_min_score: float = _float("RETRIEVAL_MIN_SCORE", 0.20)
    retrieval_min_semantic: float = _float("RETRIEVAL_MIN_SEMANTIC", 0.75)
    retrieval_query_rewrite: bool = _env("RETRIEVAL_QUERY_REWRITE", "0") != "0"
    session_ttl_minutes: int = _int("SESSION_TTL_MINUTES", 45)
    max_audio_seconds: int = _int("MAX_AUDIO_SECONDS", 12)
    rate_limit_per_minute: int = _int("RATE_LIMIT_PER_MINUTE", 120)
    cost_inr_per_million_in: float = _float("COST_INR_PER_MILLION_TOKENS_IN", 0.0)
    cost_inr_per_million_out: float = _float("COST_INR_PER_MILLION_TOKENS_OUT", 0.0)
    downtime_cost_inr_per_min: float = _float("DOWNTIME_COST_INR_PER_MIN", 0.0)
    public_base_url: str = _env("PUBLIC_BASE_URL", "")
    # Set by scripts/serve.ps1: the address uvicorn listens on (0.0.0.0 = Wi-Fi too).
    bind_host: str = _env("SHOPFLOOR_BIND", "")
    bind_port: int = _int("SHOPFLOOR_PORT", 8000)
    telegram_bot_token: str = _env("TELEGRAM_BOT_TOKEN", "")
    telegram_chat_ids: str = _env("TELEGRAM_CHAT_IDS", "")
    supervisor_telegram_chat_id: str = _env("SUPERVISOR_TELEGRAM_CHAT_ID", "")
    log_level: str = _env("LOG_LEVEL", "INFO")

    @property
    def gemini_enabled(self) -> bool:
        return bool(self.gemini_api_key)

    @property
    def is_prod(self) -> bool:
        return self.app_env.lower() in ("prod", "production")

    @property
    def live_enabled(self) -> bool:
        return self.live_backend == "genai" and bool(self.gemini_api_key)

    def live_models(self) -> list[str]:
        """Configured model first, then known defaults (deduplicated)."""
        out = [self.live_model] if self.live_model else []
        out += [m for m in LIVE_MODEL_DEFAULTS if m not in out]
        return out

    def resolved_live_api_version(self) -> str:
        # AI Studio keys serve Live on v1beta; the SDK default (v1) fails the
        # WebSocket handshake with InvalidStatus.
        return self.live_api_version or "v1beta"

    def validate(self) -> list[str]:
        """Return configuration problems. In prod these refuse startup."""
        problems: list[str] = []
        if self.is_prod:
            if self.session_secret == DEV_SESSION_SECRET or len(self.session_secret) < 24:
                problems.append("SESSION_SECRET must be set (24+ chars) when APP_ENV=prod")
            if self.live_backend not in ("fake", "genai"):
                problems.append("LIVE_BACKEND must be 'fake' or 'genai'")
        return problems


settings = Settings()
