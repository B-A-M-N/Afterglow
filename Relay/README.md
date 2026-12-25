# Afterglow Self-Hosted Relay

This folder contains everything needed to run your own private Afterglow media relay on any Linux VPS or ARM64 edge host using three minimal components: **MediaMTX** (FLV-to-MPEG-TS HLS remuxing, no transcoding), **Caddy** (automatic Let's Encrypt HTTPS), and **`relay_auth.py`** (stdlib Python 3 + SQLite session authority and revocation).

No third-party streaming provider, Docker daemon, or external database is required.

## Contents

| File | Role |
| --- | --- |
| `relay_auth.py` | Loopback HTTP auth (`127.0.0.1:19998`) and revocation (`127.0.0.1:19999`) daemon with SQLite retirement and MediaMTX kick support. |
| `mediamtx-prod.yml` | Hardened MediaMTX v1.23.0 config: strict TLS RTMPS (`:1936`), loopback MPEG-TS HLS (`127.0.0.1:18880`), loopback control API (`127.0.0.1:19997`), all unused protocols/UI disabled. |
| `Caddyfile.template` | Domain-neutral Caddy site block proxying `GET/HEAD /hls/*` and `DELETE /sessions/*`, returning `404` on all other paths. |
| `sync-rtmps-cert.sh` | Copies Caddy's Let's Encrypt certificate into `/opt/afterglow-relay/certs/` (`0600`) and restarts MediaMTX only when renewed. |
| `afterglow-*.template` | Hardened systemd service and `.path` watcher templates. |
| `relay.env.example` | Reference environment file for `/opt/afterglow-relay/relay.env`. |
| `install-relay.sh` | Idempotent installer for Linux `x86_64` and `aarch64`. |

## Prerequisites

1. A Linux server (1 vCPU / 512 MB+ RAM is enough) with `python3`, `curl`, `caddy`, and `systemd`.
2. A DNS `A` (or `AAAA`) record pointing your chosen hostname (shown below as `relay.example.invalid`) to the server.
3. Firewall rules allowing inbound TCP:
   * **`443`** — public HTTPS for VRChat viewers (`/hls/*`) and revocation (`DELETE /sessions/*`).
   * **`1936`** — RTMPS ingest from your host PC (can be restricted to your LAN/home IP if desired).
   * **`80`** — optional for ACME HTTP-01 (not needed if Caddy uses TLS-ALPN-01 on `443`).

## Quick Install

Copy the `Relay/` directory to your server and run:

```bash
sudo bash Relay/install-relay.sh \
  --domain relay.example.invalid \
  --email ops@relay.example.invalid
```

* Use `--caddy-mode standalone` on a fresh VPS that only hosts Afterglow, or `--caddy-mode append` (default) to append a guarded block to an existing `/etc/caddy/Caddyfile`.
* Use `--render-only /tmp/rendered` to preview the rendered Caddyfile and systemd units without touching system files.

On first run, `install-relay.sh` downloads and SHA-256-verifies MediaMTX `v1.23.0`, generates two independent 256-bit secrets in `/opt/afterglow-relay/relay.env` (mode `0600`), validates and reloads Caddy, syncs the TLS certificate, and starts all services.

## Verify the Relay

From your host PC:

```bash
# 1. Unauthenticated HLS request must return 401 (never 200 or 502):
curl -i https://relay.example.invalid/hls/nonexistent123/index.m3u8

# 2. RTMPS TLS handshake must pass strict CA verification (expect Verify return code: 0 (ok)):
openssl s_client -connect relay.example.invalid:1936 -servername relay.example.invalid </dev/null 2>/dev/null | grep "Verify return code"
```

Read your generated publish and revocation secrets on the server:

```bash
sudo cat /opt/afterglow-relay/relay.env
```

## Connect Afterglow Host & VRChat World

1. Open **Afterglow Host** (`Start-Afterglow-Windows.cmd` / `Start-Afterglow-Linux.sh`) and fill in the onboarding card:
   * **Viewing domain:** `https://relay.example.invalid`
   * **Publish ingest (RTMPS):** `rtmps://relay.example.invalid:1936/hls/{session}`
   * **Revocation endpoint:** `https://relay.example.invalid/sessions/{session}`
   * Paste `AFTERGLOW_PUBLISH_SECRET` and `AFTERGLOW_REVOKE_TOKEN` (stored only in your OS keyring, never in `companion.json`), and affirm the four safety statements after verifying the checks above.
2. Verify from the kit folder: `python3 -m C.companion doctor --config companion.json` (must exit `0`).
3. In Unity, launch with `AFTERGLOW_VIEW_HOST=relay.example.invalid` and run **Tools → Afterglow → 9 - Save private relay scene copy**, then upload the resulting private scene to VRChat.
