---
name: naming
description: Conventions for naming parameter bundles, domain identifiers, and sibling API or tool surfaces. Use when naming types, parameters, request/option models, or reviewing naming consistency across functions, APIs, or MCP tools.
---

# Naming conventions

Project instructions take precedence over these conventions. Key words
(`SHOULD`, `SHOULD NOT`) follow [BCP 14][bcp-14]. This skill covers semantic
and structural naming, not casing (`snake_case`, `camelCase`, `PascalCase`, or
title case follow the language or project style guide).

## Parameter bundles

*   **`*Options`:** optional behavioral controls, flags, timeouts, formatting,
    or tuning knobs where every field is optional or has a sensible default
    (for example, `SearchOptions`).
*   **`*Args`:** positional or invocation arguments forwarded to a command,
    subroutine, or tool call (for example, `ExecArgs`).
*   **`*Params`:** structured query, route, or API parameters that identify or
    filter a target resource, often mixing required and optional fields (for
    example, `ListUsersParams`).
*   **`*Request`:** body payload for a mutation or RPC call (for example,
    `CreateOrderRequest`).
*   Types SHOULD pick one suffix per concept across a module or service and
    SHOULD NOT mix `Options`, `Args`, `Params`, and `Request` for the same
    role.

## Domain consistency

*   Sibling functions, endpoints, and tools SHOULD use one canonical name per
    domain concept (for example, do not mix `user_id`, `uid`, and `account` for
    the same identifier) and consistent units (for example, `_ms` or `_s`,
    `_bytes`).
*   Names SHOULD prefer exact domain terms over vague wrappers (`data`, `info`,
    `item`, `config`, `helper`) when a narrower noun exists.
*   Collections and sequences SHOULD use plural nouns (for example, `users`);
    lookup mappings SHOULD follow the `<values>_by_<key>` pattern (for example,
    `users_by_id`).
*   Sibling operations SHOULD use consistent verbs and symmetric opposite
    pairs (for example, `list_*`/`get_*`/`create_*`/`delete_*` instead of
    mixing `fetch_*` and `get_*`).

## Review checklist

1.  Compare sibling signatures and schemas side by side.
2.  Verify every `*Options` / `*Args` / `*Params` / `*Request` type matches its
    role above.
3.  Check that identical domain concepts share one canonical name and unit.
4.  Check that existing tests and public contracts stay consistent before
    renaming public identifiers.

## References

* [Google AIP-140 (Field names)][aip-140]
* [Google AIP-122 (Resource names)][aip-122]

[aip-122]: https://google.aip.dev/122
[aip-140]: https://google.aip.dev/140
[bcp-14]: https://www.rfc-editor.org/info/bcp14
