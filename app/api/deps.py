from __future__ import annotations

from fastapi import HTTPException, Request

from app import auth
from app.container import Container

COOKIE = "ft_sup"


def get_container(request: Request) -> Container:
    return request.app.state.container


def require_supervisor(request: Request) -> dict:
    c: Container = request.app.state.container
    if c.settings.open_console:  # local/demo: no passcode, straight into the dashboard
        return {"t": "sup", "open": True}
    payload = auth.verify(c.settings.session_secret, request.cookies.get(COOKIE), "sup")
    if not payload:
        raise HTTPException(status_code=401, detail="supervisor login required")
    return payload
