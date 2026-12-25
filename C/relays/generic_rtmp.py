"""One supported relay: a generic RTMP ingest with an HLS view endpoint.

The operator supplies every destination. Nothing here is a default, and
nothing here is a credential. The publish credential lives in the keyring
under the service and user the operator names, and the viewing grant is
read-only.

The policy flags are declarations, and a declaration is not a verification.
Two things are checked here rather than trusted:

  * a flag must be a JSON boolean. The string "false" is truthy in Python, so
    a configuration written by hand would otherwise declare a policy it does
    not have;
  * the transport is checked against the destination itself. Declaring
    encrypted ingestion on a plain RTMP ingest is refused, because the
    declaration would be false.

A loopback destination is the one narrow exception, and it is recognised from
the host, not from a flag.
"""
from __future__ import annotations

from urllib.parse import urlparse

from ..relay import OperatorRelay, RelayProfile
from ..route import RoutePolicy

NAME = "generic-rtmp"

POLICY_KEYS = ("distinct_privileges", "encrypted_ingestion",
               "documented_adapter", "read_only_view")

LOOPBACK = ("127.0.0.1", "::1", "localhost")


def _loopback(url: str) -> bool:
    try:
        return (urlparse(url).hostname or "").lower() in LOOPBACK
    except ValueError:
        return False


def _declared(flags: dict, problems: list) -> dict:
    """Read the policy flags, requiring real JSON booleans.

    A flag that is absent or is not a boolean is reported and treated as false.
    `bool("false")` is True, so the naive reading would accept a configuration
    that says the opposite of what it means.
    """
    declared = {}
    for key in POLICY_KEYS:
        value = flags.get(key)
        if isinstance(value, bool):
            declared[key] = value
            continue
        if value is None:
            problems.append("the policy flag %s is not set" % key)
        else:
            problems.append("the policy flag %s must be a JSON boolean, invalid value"
                            % key)
        declared[key] = False
    return declared


def build_route(section: dict):
    """The route object for this configuration. (route, problems)."""
    profile, policy, problems = build(section)
    if problems:
        return None, problems
    return OperatorRelay(profile, policy), []


def build(config: dict):
    """Return (profile, policy, problems). Problems are plain sentences."""
    problems = []
    view = str(config.get("view_template", ""))
    publish = str(config.get("publish_template", ""))
    revoke = str(config.get("revoke_template", ""))
    if "{session}" not in view:
        problems.append("view_template must contain {session}")
    if "{session}" not in publish:
        problems.append("publish_template must contain {session}")
    if revoke and "{session}" not in revoke:
        problems.append("revoke_template must contain {session}")
    if not view.startswith("https://"):
        problems.append("the viewing URL must be HTTPS")
    if not (publish.startswith("rtmp://") or publish.startswith("rtmps://")):
        problems.append("the publish destination must be RTMP or RTMPS")
    if not config.get("credential_service") or not config.get("credential_user"):
        problems.append("the credential service and user must be named")
    publisher = tuple(config.get("publisher") or ())
    if not publisher:
        problems.append("no publisher command is configured")

    flags = config.get("policy")
    if flags is None:
        flags = {}
    if not isinstance(flags, dict):
        problems.append("the policy must be an object")
        flags = {}
    declared = _declared(flags, problems)

    # The transport is verified from the destination, not from the flag.
    if declared["encrypted_ingestion"]:
        if publish.startswith("rtmp://") and not _loopback(publish):
            problems.append(
                "encrypted ingestion is declared but the publish destination is "
                "plain RTMP; use RTMPS, or a loopback destination for a test")
        if revoke and not revoke.startswith("https://"):
            problems.append("the revocation endpoint must be HTTPS")

    policy = RoutePolicy(
        distinct_privileges=declared["distinct_privileges"],
        encrypted_ingestion=declared["encrypted_ingestion"],
        documented_adapter=declared["documented_adapter"],
        read_only_view=declared["read_only_view"],
    )
    for reason in policy.missing():
        problems.append("the relay policy is not satisfied: " + reason)

    profile = RelayProfile(
        name=str(config.get("name") or NAME),
        view_template=view,
        publish_template=publish,
        credential_service=str(config.get("credential_service", "")),
        credential_user=str(config.get("credential_user", "")),
        lifetime=float(config.get("lifetime", 6 * 3600.0)),
        publisher=publisher,
        revoke_template=revoke,
    )
    return profile, policy, problems