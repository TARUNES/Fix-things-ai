"""Environment-driven settings. Nothing deployment-specific is hard-coded elsewhere."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_SECRET = "dev-only-secret-change-me"
DEV_PASSCODE = "fixthings"


class Settings(BaseSettings):
    # env_ignore_empty: a blank line like "SUPERVISOR_PASSCODE=" means "use the default",
    # not "the passcode is an empty string".
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore",
                                      env_ignore_empty=True)

    # --- runtime ---
    app_env: Literal["local", "test", "prod"] = "local"
    log_level: str = "INFO"
    plant_name: str = "Demo Plant"
    # Operator modes. Defaults; supervisors can change them in the console (Setup > Agent).
    chat_enabled: bool = True  # type to the agent (same session, tools and safety rules)
    call_enabled: bool = True  # speak to the agent
    greeting: str = ""  # first thing the agent says; empty = a short Tanglish greeting

    # --- auth ---
    session_secret: str = DEV_SECRET
    supervisor_passcode: str = DEV_PASSCODE
    pair_token_hours: int = 24 * 14
    ws_token_seconds: int = 120
    supervisor_cookie_hours: int = 12
    open_operator_access: bool = True  # local only: operators may start calls without a pair link
    open_console: bool = True  # local/demo: the console opens straight in, no passcode

    # --- Gemini access: an API key, or a GCP project with Vertex AI ---
    gemini_api_key: str = ""  # AI Studio key (free tier), or a Vertex express key with GEMINI_VERTEX
    gemini_vertex: bool = False  # true: the key is a Vertex AI express-mode key
    google_cloud_project: str = ""
    google_cloud_location: str = "us-central1"  # Vertex region for text/embedding models

    # --- Gemini Live (verify model + region on build day) ---
    live_backend: Literal["fake", "genai"] = "fake"  # "fake" is the scripted model for tests
    live_model: str = ""  # empty: the default for the endpoint (see app/genai_client.py)
    live_api_version: str = ""  # empty: v1beta on the Gemini API (Live is not served on v1)
    live_location: str = "us-central1"
    live_voice: str = "Puck"
    live_language_hint: str = ""  # e.g. "ta-IN"; empty lets the model code-switch freely
    vad_start_sensitivity: Literal["low", "high"] = "high"
    vad_end_sensitivity: Literal["low", "high"] = "low"
    vad_prefix_padding_ms: int = 120
    vad_silence_ms: int = 700

    # --- text + embeddings ---
    text_backend: Literal["none", "genai"] = "none"
    text_model: str = "gemini-2.5-flash"
    embed_backend: Literal["hash", "genai"] = "hash"
    embed_model: str = "gemini-embedding-001"
    embed_dim: int = 768
    embed_batch_size: int = 0  # 0: auto (50 on the Gemini API, 1 on Vertex)

    # --- retrieval ---
    retrieval_top_k: int = 5
    retrieval_min_score: float | None = None  # None -> backend default (see retrieval.service)
    same_machine_boost: float = 0.05

    # --- storage ---
    store_backend: Literal["memory", "file", "firestore"] = "file"
    store_path: str = "var/store.json"
    blob_backend: Literal["local", "gcs"] = "local"
    blob_path: str = "var/uploads"
    gcs_bucket: str = ""

    # --- messaging ---
    messenger: Literal["log", "whatsapp", "twilio", "telegram"] = "log"
    supervisor_contact: str = ""  # phone (whatsapp/twilio) or chat id (telegram)
    whatsapp_token: str = ""
    whatsapp_phone_number_id: str = ""
    whatsapp_api_version: str = "v21.0"
    whatsapp_template_work_order: str = "work_order_alert"
    whatsapp_template_escalation: str = "supervisor_alert"
    whatsapp_template_lang: str = "en"
    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_whatsapp_from: str = "whatsapp:+14155238886"
    telegram_bot_token: str = ""

    # --- agent rules ---
    downtime_escalation_minutes: int = 120
    unintelligible_limit: int = 2
    max_session_seconds: int = 300
    wo_number_start: int = 1000
    max_concurrent_calls: int = 20
    auto_seed_demo: bool = False  # load the synthetic demo data on first start (never in prod)
    # cost model (set from Google's current pricing page; 0 = not configured)
    cost_inr_per_million_tokens_in: float = 0.0
    cost_inr_per_million_tokens_out: float = 0.0

    @model_validator(mode="after")
    def _validate(self) -> Settings:
        problems: list[str] = []
        if self.app_env == "prod":
            if self.session_secret == DEV_SECRET or len(self.session_secret) < 24:
                problems.append("SESSION_SECRET must be set to a random value of 24+ chars")
            if self.supervisor_passcode == DEV_PASSCODE or len(self.supervisor_passcode) < 8:
                problems.append("SUPERVISOR_PASSCODE must be set (8+ chars)")
            if self.open_operator_access:
                problems.append("OPEN_OPERATOR_ACCESS must be false in prod")
            if self.open_console:
                problems.append("OPEN_CONSOLE must be false in prod")
            if self.auto_seed_demo:
                problems.append("AUTO_SEED_DEMO must be false in prod")
        uses_gemini = "genai" in (self.live_backend, self.text_backend, self.embed_backend)
        if uses_gemini and not (self.gemini_api_key or self.google_cloud_project):
            problems.append("set GEMINI_API_KEY (free key from aistudio.google.com) or "
                            "GOOGLE_CLOUD_PROJECT to use Gemini")
        if self.store_backend == "firestore" and not self.google_cloud_project:
            problems.append("GOOGLE_CLOUD_PROJECT is required for STORE_BACKEND=firestore")
        if self.blob_backend == "gcs" and not self.gcs_bucket:
            problems.append("GCS_BUCKET is required when BLOB_BACKEND=gcs")
        if self.messenger == "whatsapp" and not (
            self.whatsapp_token and self.whatsapp_phone_number_id
        ):
            problems.append("WHATSAPP_TOKEN and WHATSAPP_PHONE_NUMBER_ID are required")
        if self.messenger == "twilio" and not (self.twilio_account_sid and self.twilio_auth_token):
            problems.append("TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN are required")
        if self.messenger == "telegram" and not self.telegram_bot_token:
            problems.append("TELEGRAM_BOT_TOKEN is required")
        if problems:
            raise ValueError("; ".join(problems))
        return self

    @property
    def is_prod(self) -> bool:
        return self.app_env == "prod"

    def public_view(self) -> dict:
        """Settings safe to print: secrets are redacted."""
        secret_words = ("secret", "token", "passcode", "api_key")
        out = {}
        for key, value in self.model_dump().items():
            out[key] = "***" if value and any(w in key for w in secret_words) else value
        return out


@lru_cache
def get_settings() -> Settings:
    return Settings()
