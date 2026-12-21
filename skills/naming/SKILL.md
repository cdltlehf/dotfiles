---
name: naming
description: Conventions for semantic and structural naming of parameter bundles, collections, mappings, booleans, functions, methods, conversions, units, and sibling API or tool surfaces. Use when naming types, variables, functions, methods, parameters, request or option models, or reviewing naming consistency across code, APIs, or Model Context Protocol (MCP) tools.
---

# Naming conventions

Project instructions and the language's official style guide take precedence
over these conventions. Key words (`SHOULD`, `SHOULD NOT`, `MAY`) follow
[BCP 14][bcp-14]. This skill covers semantic and structural naming, not casing
(`snake_case`, `camelCase`, `PascalCase`, or title case follow the language or
project style guide).

## Parameter bundles

*   **`*Options`:** optional behavioral controls, flags, timeouts, formatting,
    or tuning knobs where every field is optional or has a sensible default,
    such as `SearchOptions`.
*   **`*Args`:** positional or invocation arguments forwarded to a command,
    subroutine, or tool call, such as `ExecArgs`.
*   **`*Params`:** structured query, route, or API parameters that identify or
    filter a target resource, often mixing required and optional fields, such as
    `ListUsersParams`.
*   **`*Request`:** body payload for a mutation or RPC call, such as
    `CreateOrderRequest`.
*   Types SHOULD pick one suffix per concept across a module or service and
    SHOULD NOT mix `Options`, `Args`, `Params`, and `Request` for the same
    role.

## Collections and mappings

*   Collections and sequences SHOULD use plural nouns, such as `users` or
    `user_ids`. Use container affixes (`list_of_*`, `*_list`, `*_set`) only
    when distinguishing different collections in the same scope.
*   Lookup mappings SHOULD distinguish cardinality:
    * 1:1: `<value>_by_<key>`, such as `user_by_id`
    * 1:N: `<values>_by_<key>`, such as `users_by_group`
    * Composite keys: `*_by_<keys>`

## Booleans

*   Code variables and functions SHOULD use predicate prefixes (`is_*`,
    `has_*`, `can_*`, `should_*`).
*   Wire/API schema fields and DTO models SHOULD omit `is_` and use adjectives
    or participles, such as `active` or `enabled`, per [Google API Improvement
    Proposals (AIP) 140][aip-140]. Keep `has_*`, `can_*`, or `should_*` when
    omitting them would obscure intent.

## Functions, methods, and conversions

*   Standalone functions SHOULD start with verbs to avoid shadowing variables.
    Nouns SHOULD be reserved for fields, properties (such as Python
    `@property`), or language-idiomatic zero-argument accessors.
*   Verb prefixes SHOULD reflect cost, failure mode, and side effects:
    *   `get_*`: direct lookup of an existing value (may fail if missing)
    *   `find_*`: search that returns empty or null when missing
    *   `fetch_*`: remote or network I/O retrieval
    *   `load_*`: local disk, cache, or configuration read
    *   `calculate_*`: numeric or arithmetic derivation (for example,
        `calculate_total`)
    *   `compute_*`: broader algorithmic derivation (for example,
        `compute_hash`)
    *   `build_*`: in-memory assembly without persistence
    *   `create_*`: new entity or resource creation (often persistent)
*   Conversion methods and constructors SHOULD distinguish receiver and intent
    (see [Rust API Guidelines][rust-naming]):
    *   `as_*` (instance method): cheap view or non-allocating conversion
    *   `to_*` (instance method): conversion or serialization
    *   `into_*` (instance method): consuming or ownership-transferring
        conversion in languages with move semantics
    *   `from_*` (class/static constructor on target type): reverse conversion
        or construction, such as `Order.from_domain(order)`
    *   `parse_*` (function or static constructor): text to structured value
    *   `format_*` (function or method): structured value to text

## Time, counts, and units

*   Timestamps SHOULD use `*_at`, such as `created_at`.
*   Calendar dates SHOULD use `*_date`, such as `due_date`.
*   Counts SHOULD use `*_count`, such as `retry_count`.
*   Raw numeric durations and sizes SHOULD include unit suffixes (`*_ms`, `*_s`,
    `*_bytes`). Strong types, such as `datetime`, `timedelta`, or `Duration`,
    MAY omit them.

## Domain consistency

*   Sibling functions, endpoints, and tools SHOULD use one canonical name per
    domain concept. For example, don't mix `user_id`, `uid`, and `account` for
    the same identifier.
*   Names SHOULD prefer exact domain terms over vague wrappers (`data`, `info`,
    `item`, `helper`) when a narrower noun exists.
*   Sibling operations with identical semantics SHOULD use one consistent verb
    (for example, don't mix `fetch_user` and `get_order` if both are remote
    calls) and symmetric opposite pairs (`create`/`delete`, `open`/`close`,
    `start`/`stop`, `enable`/`disable`, `add`/`remove`, `encode`/`decode`).

## Language-specific overrides

Where a language's mainstream convention diverges from the defaults preceding:

*   **Go:** omit `Get` on simple accessors (`user.Name()`), use `New*` for
    constructors, and use concise scope-proportional names (`ctx`, `cfg`).
*   **Rust:** `get` commonly returns `Option` rather than failing; prefer
    `From`/`TryFrom`/`FromStr` traits over free `from_*` functions.
*   **SQL:** boolean columns commonly keep `is_*` or `has_*` prefixes.
*   **REST endpoints:** use HTTP methods with plural nouns (`GET /users`,
    `POST /orders`) instead of verb prefixes.

## Review checklist

1.  Compare sibling signatures and schemas side by side.
2.  Verify every `*Options`, `*Args`, `*Params`, and `*Request` type matches
    its preceding role.
3.  Verify collections, mappings, booleans, verb semantics, conversions, and
    time or unit suffixes follow the preceding rules (or language overrides).
4.  Check that identical domain concepts share one canonical name, avoid vague
    wrappers, and use consistent verbs and symmetric opposite pairs.
5.  Check that existing tests and public contracts stay consistent before
    renaming public identifiers.

## References

* [Google AIP-140: Field names][aip-140]
* [Rust API Guidelines: Naming][rust-naming]
* [Swift API Design Guidelines][swift-naming]

[aip-140]: https://google.aip.dev/140
[bcp-14]: https://www.rfc-editor.org/info/bcp14
[rust-naming]: https://rust-lang.github.io/api-guidelines/naming.html
[swift-naming]: https://www.swift.org/documentation/api-design-guidelines/
