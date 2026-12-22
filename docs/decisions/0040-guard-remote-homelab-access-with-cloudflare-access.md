---
status: accepted
date: 2026-12-22
---

# Guard remote homelab access with Cloudflare Access

## Context and Problem Statement

The gateway publishes port 18000 on `127.0.0.1` only, and remote requests to `*.${SELFHOST_DOMAIN}` reach it through a Cloudflare Tunnel that runs outside this repository.
API routes check the gateway's Bearer key with the `protect` snippet, but browser UIs, such as the MCP Inspector, cannot send that key, and the inspector calls `mcp-server` directly without it.
Where does authentication for remote requests live?

## Decision Outcome

* [Cloudflare Access](https://developers.cloudflare.com/cloudflare-one/policies/access/) guards every public hostname before the tunnel.
* Paths for clients that cannot complete an Access login, such as `/mcp` on the `mcp` host, bypass Access and rely on the gateway's Bearer key.
* Browser-only routes, such as `mcp-inspector`, add no gateway authentication; remotely, Access is their only guard.
* The tunnel and Access policies stay outside the repository, and this record names no machine that runs them.

### Consequences

* Good, because browser UIs need no extra secret, and the gateway keeps one API key.
* Bad, because the repository cannot show or test the remote guard, so a new public hostname without an Access policy is open.
* Bad, because any local process can use browser-only routes through `*.localhost:18000` without authentication.

## More Information

Revisit this decision if the homelab stops using Cloudflare Tunnel or Access, or if the gateway publishes its port beyond `127.0.0.1`.
