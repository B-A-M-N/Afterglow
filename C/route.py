"""Viewing sessions and the relay boundary.

The types here describe what a relay adapter must provide. Nothing in this
module talks to a service, so importing it is safe and needs no credential.

The important property: a ViewerSession carries a viewing URL and nothing
else. Publish credentials live inside the worker that owns them.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


class RelayError(Exception):
    """The relay could not do what was asked."""


class NotConfigured(RelayError):
    """No adapter is configured for this profile. This is a normal state."""


@dataclass(frozen=True)
class ViewerSession:
    """A viewing session. Safe to hand to the room, except for view_url,
    which is a bearer link and must be shared deliberately."""
    session_id: str        # local correlation only
    view_url: str          # sensitive: deliberately shared with viewers
    expires_at: float      # local monotonic stop deadline


class Relay(Protocol):
    def open(self, profile) -> ViewerSession: ...
    def start(self, media_pipe) -> None: ...
    def ready(self) -> bool: ...
    def stop(self) -> None: ...
    def revoke(self) -> bool: ...


class RoutePolicy:
    """Rules a production adapter must satisfy before it may be enabled.

    String inequality between a publish key and a view key is not proof of
    separation. An adapter is enabled only when the provider's own permission
    model grants distinct publish and view privileges, which the operator
    verifies with accounts and streams they control.
    """

    def __init__(self, distinct_privileges: bool = False,
                 encrypted_ingestion: bool = False,
                 documented_adapter: bool = False,
                 read_only_view: bool = False):
        self.distinct_privileges = distinct_privileges
        self.encrypted_ingestion = encrypted_ingestion
        self.documented_adapter = documented_adapter
        self.read_only_view = read_only_view

    def missing(self) -> list:
        missing = []
        if not self.distinct_privileges:
            missing.append("distinct publish and view privileges")
        if not self.encrypted_ingestion:
            missing.append("encrypted ingestion")
        if not self.documented_adapter:
            missing.append("a documented adapter")
        if not self.read_only_view:
            missing.append("a read-only viewing grant")
        return missing

    def enable(self) -> None:
        missing = self.missing()
        if missing:
            raise NotConfigured("relay not enabled: " + ", ".join(missing))


def new_session_id() -> str:
    import secrets
    return secrets.token_urlsafe(24)


def expired(session: ViewerSession, now: float) -> bool:
    return now >= session.expires_at