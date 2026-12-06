"""One place that decides how to reach Gemini: API key (AI Studio or Vertex express) or Vertex
with a GCP project and Application Default Credentials."""

from __future__ import annotations

from app.config import Settings

# Model IDs differ between the two endpoints. Verify against the docs on build day.
LIVE_MODEL_DEFAULT = {
    "studio": "gemini-2.5-flash-native-audio-preview-12-2025",
    "vertex": "gemini-live-2.5-flash-native-audio",
}


def endpoint(settings: Settings) -> str:
    """'studio' = Gemini API with an AI Studio key; 'vertex' = Vertex AI (express key or project)."""
    if settings.gemini_api_key and not settings.gemini_vertex:
        return "studio"
    return "vertex"


def live_model(settings: Settings) -> str:
    return settings.live_model or LIVE_MODEL_DEFAULT[endpoint(settings)]


def live_api_version(settings: Settings) -> str | None:
    """The Gemini API serves the Live API on v1beta; the SDK may default to v1, which the
    server rejects during the WebSocket handshake (seen as `InvalidStatus`)."""
    if settings.live_api_version:
        return settings.live_api_version
    return "v1beta" if endpoint(settings) == "studio" else None


def make_client(settings: Settings, location: str | None = None, api_version: str | None = None):
    from google import genai
    from google.genai import types

    extra = {"http_options": types.HttpOptions(api_version=api_version)} if api_version else {}
    if settings.gemini_api_key:
        if settings.gemini_vertex:  # Vertex AI express mode key
            return genai.Client(vertexai=True, api_key=settings.gemini_api_key, **extra)
        return genai.Client(api_key=settings.gemini_api_key, **extra)
    return genai.Client(vertexai=True, project=settings.google_cloud_project,
                        location=location or settings.google_cloud_location, **extra)
