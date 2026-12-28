---
name: naming
description: Conventions for casing and for semantic and structural naming of parameter bundles, collections, mappings, booleans, functions, methods, conversions, units, and sibling API or tool surfaces. Use when naming types, variables, functions, methods, parameters, request or option models, or reviewing naming consistency across code, APIs, or Model Context Protocol (MCP) tools.
---

# Naming conventions

Project instructions, then the Google Style Guide or the language's official
guide, take precedence over these conventions. Key words (`SHOULD`,
`SHOULD NOT`, `MAY`) follow [BCP 14][bcp-14].

## Casing

*   **Code identifiers:** follow the project's style guide, else the
    [Google Style Guide][google-style-guides] or the language's official guide.
    Acronym casing differs by language (`HTTPServer` vs. `HttpServer`); follow
    that guide and keep one form per codebase.
*   **File names:** source files, executables included, follow the language's
    style guide, such as underscores in shell and Python (`make_template`);
    other files and directories use lowercase with hyphens ([Google developer
    docs][google-filenames]). Names fixed by a tool, such as Git hooks, stay.
*   **Environment variables:** `UPPER_SNAKE_CASE`.
*   **Wire fields:** follow the casing an API already uses. Protocol Buffers
    fields are `lower_snake_case` ([AIP-140][aip-140]) and map to
    `lowerCamelCase` in [JSON][proto-json].
*   **URL paths:** collection IDs are `camelCase` ([AIP-122][aip-122]), such as
    `/users/{user}/bookShelves`; resource IDs are lowercase with hyphens.
*   **CLI long options:** lowercase words joined by hyphens, such as
    `--dry-run` ([GNU long options][gnu-options]).
*   **HTML and CSS:** lowercase; class names and IDs use hyphens
    (`user-profile`) ([Google HTML/CSS Style Guide][google-htmlcss]).

## Universal rules

### Parameter bundles

*   **`*Options`:** optional behavioral controls, flags, timeouts, formatting,
    or tuning knobs where every field is optional or has a sensible default,
    such as `SearchOptions`.
*   **`*Args`:** arguments to a command, subroutine, or tool, such as
    `ExecArgs`; Model Context Protocol (MCP) tool inputs belong here.
*   **`*Params`:** query or path parameters passed apart from a request body,
    such as `ListUsersParams`.
*   **`*Request`:** the request of an API method, named after the method per
    [Google AIP-133][aip-133] rather than client SDKs' `*Params`, such as
    `CreateOrderRequest`.
*   Types SHOULD pick one suffix per concept across a module or service and
    SHOULD NOT mix `Options`, `Args`, `Params`, and `Request` for the same
    role.

### Collections and mappings

*   Collections and sequences SHOULD use plural nouns, such as `users` or
    `user_ids`. Use container affixes (`list_of_*`, `*_list`, `*_set`) only
    when distinguishing different collections in the same scope.
*   Lookup mappings SHOULD distinguish cardinality:
    * 1:1: `<value>_by_<key>`, such as `user_by_id`
    * 1:N: `<values>_by_<key>`, such as `users_by_group`
    * Composite keys: `*_by_<keys>`

### Verbs for functions and methods

*   Standalone functions SHOULD start with verbs to avoid shadowing variables.
*   Verb prefixes SHOULD reflect cost, failure mode, and side effects:
    *   `find_*`: search that returns empty or null when missing
    *   `fetch_*`: remote or network I/O retrieval
    *   `load_*`: local disk, cache, or configuration read
    *   `calculate_*`: numeric or arithmetic derivation, such as
        `calculate_total`
    *   `compute_*`: broader algorithmic derivation, such as `compute_hash`
    *   `build_*`: in-memory assembly without persistence
    *   `create_*`: new entity or resource creation, often persistent

### Time, counts, and units

*   Timestamps SHOULD use `*_at`, such as `created_at`.
*   Calendar dates SHOULD use `*_date`, such as `due_date`.
*   Counts SHOULD use `*_count`, such as `retry_count`.
*   Raw numeric durations and sizes SHOULD include unit suffixes (`*_ms`, `*_s`,
    `*_bytes`). Strong types, such as `datetime`, `timedelta`, or `Duration`,
    MAY omit them.
*   In APIs following [Google AIP-142][aip-142], timestamps end in `*_time`.

### Domain consistency

*   Sibling functions, endpoints, and tools SHOULD use one canonical name per
    domain concept. For example, don't mix `user_id`, `uid`, and `account` for
    the same identifier.
*   Names SHOULD prefer exact domain terms over vague wrappers (`data`, `info`,
    `item`, `helper`) when a narrower noun exists.
*   Sibling operations with identical semantics SHOULD use one consistent verb
    and symmetric opposite pairs (`create`/`delete`, `open`/`close`,
    `start`/`stop`, `enable`/`disable`, `add`/`remove`, `encode`/`decode`).

## Where conventions diverge by language feature or layer

*   **Conversions and constructors:**
    *   Put `from_*` on the target type as a class or static constructor, and
        `as_*` (cheap view) or `to_*` (conversion/serialization) on the source
        instance. In languages with move semantics, add `into_*` for
        consuming conversions (see [Rust API Guidelines][rust-naming]).
    *   Reserve `parse_*` (text to structured) and `format_*` (structured to
        text) for string boundaries.
*   **Accessors and `get_*`:**
    *   Reserve nouns for fields, properties, and zero-argument accessors in
        languages whose official style guide omits `get_` (such as [Effective
        Go][effective-go], [Rust API Guidelines][rust-naming], and [Swift API
        Design Guidelines][swift-naming]); use `get_*` for procedural lookups.
    *   Follow the language's standard library contract for missing-value
        behavior on `get` (for example, returning an optional/nullable value
        rather than failing).
*   **Booleans:**
    *   Code variables, functions, and SQL columns commonly use `is_*`,
        `has_*`, `can_*`, and `should_*`.
    *   Wire/API schemas and DTOs SHOULD omit `is_` and use adjectives or
        participles (`active`, `enabled`) per [Google AIP-140][aip-140]; keep
        `has_*`, `can_*`, or `should_*` when omitting them obscures intent.
*   **REST endpoints:** use HTTP methods with plural nouns (`GET /users`,
    `POST /orders`) instead of verb prefixes.

## Review checklist

1.  Compare sibling signatures and schemas side by side.
2.  Verify every `*Options`, `*Args`, `*Params`, and `*Request` type matches
    its preceding role.
3.  Verify collections, mappings, verb semantics, and time or unit suffixes
    follow the universal rules.
4.  Verify constructors, accessors, booleans, and REST paths match the target
    language or layer convention.
5.  Check that identical domain concepts share one canonical name, avoid vague
    wrappers, and use symmetric opposite pairs.

## References

* [Effective Go][effective-go]
* [Google AIP-140: Field names][aip-140]
* [Google AIP-142: Time and duration][aip-142]
* [Rust API Guidelines: Naming][rust-naming]
* [Swift API Design Guidelines][swift-naming]

[aip-122]: https://google.aip.dev/122
[aip-133]: https://google.aip.dev/133
[aip-140]: https://google.aip.dev/140
[aip-142]: https://google.aip.dev/142
[bcp-14]: https://www.rfc-editor.org/info/bcp14
[effective-go]: https://go.dev/doc/effective_go
[gnu-options]: https://www.gnu.org/prep/standards/html_node/Option-Table.html
[google-filenames]: https://developers.google.com/style/filenames
[google-htmlcss]: https://google.github.io/styleguide/htmlcssguide.html
[google-style-guides]: https://google.github.io/styleguide/
[proto-json]: https://protobuf.dev/programming-guides/json/
[rust-naming]: https://rust-lang.github.io/api-guidelines/naming.html
[swift-naming]: https://www.swift.org/documentation/api-design-guidelines/
