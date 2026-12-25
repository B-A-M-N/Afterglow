"""Afterglow companion: one session, one program output, one browsing context.

Nothing here is reachable from a web page. The control channel is in-process;
a separate overlay must connect over a user-restricted local socket or a
Windows named pipe carrying a fresh session capability, sequence numbers, an
expiry and the fixed action schema from session.ACTIONS.
"""

__all__ = ["session", "policy", "browser", "program", "application", "route",
           "relay", "probe", "companion", "encoders", "publishers", "relays"]