# Private home lab deployment (reference)

This page describes how the optional private home lab service is meant to run. The public site at
`ghostbridge.innerchispa.us` does not use any of it: it is a browser simulation with synthetic events.

Nothing here names a real host, user, address or device. Real values live in a private folder outside this repository.

## Shape

```
Home Assistant (owner's LAN)
        ^  HTTP, read allowlist; two controlled writes (see HA_SECURITY_POLICY)
        |
ghostbridge.homelab service  -- binds 127.0.0.1 only
        |  reads / appends
        v
private SQLite ledger (SHA-256 hash chain)  ->  nightly verified backup
```

The ledger is a hash chain: each row's hash covers the previous row's hash and its own canonical JSON. It is not a Merkle tree.
`docs/verify/verify_evidence.py` re-checks an exported ledger without importing any GhostBridge code.

## Service

Run as a user-level systemd unit so it needs no root and no open port:

```ini
[Unit]
Description=GhostBridge home lab (read-only evidence service)
After=network-online.target

[Service]
Type=simple
WorkingDirectory=<path to a checkout of this repository>
Environment=PYTHONUNBUFFERED=1
Environment=GHOSTBRIDGE_PRIVATE_DIR=<private folder outside the checkout>
EnvironmentFile=-<private folder>/ha.env
ExecStart=<python> -m ghostbridge.homelab --config <private folder>/homelab.json service --host 127.0.0.1 --port 8770
Restart=always
RestartSec=5

[Install]
WantedBy=default.target
```

`ha.env` holds `GHOSTBRIDGE_HA_URL`, `GHOSTBRIDGE_HA_TOKEN` and `GHOSTBRIDGE_OPERATOR_TOKEN`. It is never committed.

## Endpoints (read only)

`/api/ghostbridge/health`, `/sensors`, `/events`, `/incidents`, `/evidence/{case_id}`, `/receipts/{receipt_id}`.
Mutating HTTP methods are refused. Reaching the service from another machine needs an authenticated tunnel or gateway;
the port must never be exposed to the internet.

## Operations

```
systemctl --user status ghostbridge-homelab.service
journalctl --user -u ghostbridge-homelab.service -f
python -m ghostbridge.homelab --config <private folder>/homelab.json verify
```

Backups and restore: see `GHOSTBRIDGE_BACKUP_RECOVERY.md`. Safety limits: see `GHOSTBRIDGE_HA_SECURITY_POLICY.md`.

## Reaching the service from a workstation (SSH tunnel)

The service listens on the server's loopback only, so a workstation reaches it through an SSH tunnel, never through an open port.

1. On the workstation, create a key used only for this: `ssh-keygen -t ed25519 -f ~/.ssh/gb_tunnel_ed25519 -C ghostbridge-tunnel`.
2. On the server, add the **public** key to `~/.ssh/authorized_keys` with these restrictions, so the key can forward one port and nothing else (no shell, no other forwarding):

   ```
   restrict,port-forwarding,permitopen="127.0.0.1:8770" ssh-ed25519 AAAA... ghostbridge-tunnel
   ```

3. Open the tunnel and leave it running:

   ```
   ssh -i ~/.ssh/gb_tunnel_ed25519 -N -L 127.0.0.1:8770:127.0.0.1:8770 -o ExitOnForwardFailure=yes <user>@<server>
   ```

4. Browse `http://127.0.0.1:8770/live-lab`, or run the read-only probe. The probe takes the operator token from the environment and never prints it:

   ```
   GB_OPERATOR_TOKEN=<operator token> node tools/live_lab_e2e.mjs
   ```

The probe sends no light request and approves nothing. It checks that unauthenticated and URL-token requests are refused, that the operator token cannot approve or reject,
that the ledger verifies, and that every zone is LIVE with a valid timestamp. It exits 3 (blocked), not 0, when the tunnel or the token is missing.
The Home Assistant token stays on the server. Workstations never hold it.
