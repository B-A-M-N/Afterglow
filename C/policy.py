"""Destination policy, enforced outside the web page.

The browser must not be able to talk to a private address, a local service, a
loopback port, or a machine the user did not name. Policy is applied to the
initial request and to every redirect and subresource, so a public page cannot
bounce the browser into a private network.

String checks are syntax only. They cannot prove where DNS resolves, which is
why this runs as a hard gate in front of the network, not as a note in a UI.
"""
from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass
from urllib.parse import urlsplit

ALLOWED_SCHEMES = ("https",)
# Local libraries are a separate, explicitly authorized adapter. Browsing
# never reaches them through this policy.
LOCAL_SCHEMES = ("file",)

PRIVATE_SUFFIXES = (
    ".local", ".internal", ".lan", ".home", ".corp", ".test", ".invalid",
    ".onion", ".localhost", ".localdomain",
)

HOST_RE = re.compile(r"^(?=.{1,253}$)[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$")


class Refused(Exception):
    """The destination is not permitted. The message is safe to show a user."""


@dataclass(frozen=True)
class Verdict:
    url: str
    host: str
    ok: bool
    reason: str = ""


def _is_ip_literal(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


def _is_private_host(host: str) -> bool:
    if _is_ip_literal(host):
        return True
    return any(host.endswith(suffix) for suffix in PRIVATE_SUFFIXES)


def classify(url: str, allow_local: bool = False,
             allow_alt_port: bool = False) -> Verdict:
    """Decide whether a URL may be requested at all.

    allow_local is for the authorized local-library adapter only. It is never
    set for the browsing session. allow_alt_port permits unprivileged HTTPS
    ports (1024-65535) for non-document media subresources on public hosts.
    """
    if not isinstance(url, str) or not url or len(url) > 2048:
        return Verdict(url or "", "", False, "empty or oversized address")
    if any(ord(c) < 33 or ord(c) == 127 for c in url):
        return Verdict(url, "", False, "control character in address")
    if "\\" in url:
        return Verdict(url, "", False, "backslash in address")
    try:
        parts = urlsplit(url)
    except ValueError as exc:
        return Verdict(url, "", False, "unparseable address: %s" % exc)
    scheme = (parts.scheme or "").lower()
    allowed = LOCAL_SCHEMES if allow_local else ()
    if scheme not in ALLOWED_SCHEMES and scheme not in allowed:
        return Verdict(url, parts.hostname or "", False, "only https is permitted")
    if scheme in LOCAL_SCHEMES:
        # An explicitly authorized local library. A file address has no host,
        # which is normal here and refused everywhere else.
        return Verdict(url, parts.hostname or "", True)
    host = (parts.hostname or "").lower().rstrip(".")
    if not host:
        return Verdict(url, "", False, "no host")
    if parts.username or parts.password:
        return Verdict(url, host, False, "credentials in the address are refused")
    try:
        port = parts.port
    except ValueError:
        return Verdict(url, host, False, "invalid port")
    if port is not None and port != 443:
        if not (allow_alt_port and 1024 <= port <= 65535):
            return Verdict(url, host, False, "non-default port")
    if allow_local and scheme in LOCAL_SCHEMES:
        return Verdict(url, host, True)
    if _is_private_host(host):
        return Verdict(url, host, False, "private, local or numeric destination")
    if not HOST_RE.match(host):
        return Verdict(url, host, False, "host is not a public DNS name")
    return Verdict(url, host, True)


def require(url: str, allow_local: bool = False) -> str:
    verdict = classify(url, allow_local=allow_local)
    if not verdict.ok:
        raise Refused(verdict.reason)
    return url


def same_site(a: str, b: str) -> bool:
    """Used only for informational grouping, never for permission."""
    return classify(a).host == classify(b).host


def routable_host(host: str) -> bool:
    """The check the browser router applies per hop."""
    return classify("https://%s/" % host).ok