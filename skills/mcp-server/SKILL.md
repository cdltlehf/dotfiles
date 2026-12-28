---
name: mcp-server
description: Design, build, and review Model Context Protocol (MCP) servers and tool surfaces. Use when adding or modifying MCP tools, schemas, transport configuration, or reviewing an MCP server's consistency before finalizing.
---

# MCP server

Project instructions take precedence over these conventions. Key words
(`MUST`, `SHOULD`) follow [BCP 14][bcp-14].

## Transport and security

*   HTTP MCP servers SHOULD use stateless transport (see the [MCP transports
    specification][mcp-transports]) unless per-session state or
    server-to-client requests (such as sampling or elicitation) are required.
*   HTTP MCP servers MUST validate `Origin` headers and SHOULD bind local
    servers to localhost to prevent DNS rebinding; remote servers SHOULD enforce
    authentication (see the [MCP transports specification][mcp-transports]).

## Tool design and consistency

*   Tool definitions SHOULD declare explicit `outputSchema` when callers
    consume structured results.
*   Sibling tools operating on the same resource or domain SHOULD use symmetric
    names, verbs, parameter names, and error reporting (see `naming` for
    `Options`/`Args`/`Params` distinctions).
*   Tools SHOULD group cohesive optional parameters into an `*Options` model
    rather than exceeding function-signature lint limits or adding
    lint-suppression comments (such as `# ruff: ignore[...]`).

## Surface review procedure

1.  List every tool side by side: name, verb, required/optional parameters,
    `outputSchema`, and error behavior.
2.  Flag asymmetric names, duplicated concepts with different parameter names,
    inconsistent error reporting, untyped responses, or wide optional parameter
    lists.
3.  Verify the transport matches actual state requirements (stateless by
    default) and enforces appropriate HTTP security controls.

[bcp-14]: https://www.rfc-editor.org/info/bcp14
[mcp-transports]: https://modelcontextprotocol.io/specification/2025-11-25/basic/transports
