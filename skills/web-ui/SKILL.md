---
name: web-ui
description: Conventions and review checklist for web user interfaces, including visual design, usability heuristics, semantic HTML, WAI-ARIA, WCAG 2.2 accessibility, and oklch/srgb color spaces. Use when building or reviewing web UI markup, styles, or interactive components.
---

# Web UI

Project instructions take precedence over these conventions. Key words
(`MUST`, `SHOULD`, `MAY`) follow [BCP 14][bcp-14].

## Design and usability

*   Visual design and structure SHOULD follow [Ten Principles for Good
    Design][good-design].
*   Interactive behavior and usability SHOULD follow [10 Usability Heuristics
    for User Interface Design][usability-heuristics].

## Markup and accessibility

*   Markup SHOULD use semantic elements and avoid generic containers, such as
    `<div>` and `<span>`, when a semantic element exists.
*   Accessible markup and dynamic states SHOULD adhere to [W3C Web
    Accessibility Initiative Accessible Rich Internet Applications
    (WAI-ARIA)][wai-aria] when native semantic elements are insufficient.
*   Components with no native element, such as breadcrumbs, SHOULD follow
    the structure, roles, and states of the matching [WAI-ARIA Authoring
    Practices Guide (APG)][apg] pattern.
*   Interfaces MUST conform to [W3C Web Content Accessibility Guidelines
    (WCAG) 2.2][wcag-2.2] Level AA and MAY meet Level AAA criteria where
    feasible.

## Color

*   Palette derivation (for example `color-mix(in oklch, ...)`) SHOULD use
    `oklch`, and optical alpha blending (for example `color-mix(in srgb, ...)`)
    SHOULD use `srgb` (color spaces are defined in [CSS Color 4][css-color-4];
    `color-mix()` syntax is defined in [CSS Color 5][css-color-5]).

## Review checklist

1.  Check visual design, hierarchy, and usability heuristics (feedback,
    consistency, error prevention).
2.  Check semantic elements, headings, landmarks, and keyboard/focus order.
3.  Verify contrast, labels, ARIA states, and error feedback against WCAG 2.2
    Level AA (use `accessibility` for full audits).
4.  Confirm color derivation uses `oklch` and alpha blending uses `srgb`.

[apg]: https://www.w3.org/WAI/ARIA/apg/patterns/
[bcp-14]: https://www.rfc-editor.org/info/bcp14
[css-color-4]: https://www.w3.org/TR/css-color-4/
[css-color-5]: https://www.w3.org/TR/css-color-5/
[good-design]: https://www.vitsoe.com/us/about/good-design
[usability-heuristics]: https://www.nngroup.com/articles/ten-usability-heuristics/
[wai-aria]: https://www.w3.org/TR/wai-aria/
[wcag-2.2]: https://www.w3.org/TR/WCAG22/
