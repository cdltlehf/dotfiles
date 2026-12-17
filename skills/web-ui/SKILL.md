---
name: web-ui
description: Conventions for graphical and web user interfaces, including semantic HTML, WAI-ARIA, WCAG 2.2 accessibility, and oklch/srgb color mixing. Use when building or reviewing web UI markup, styles, or interactive components.
---

# Web UI

Project instructions take precedence over these conventions.

## Design and usability

*   Agents MAY consult [Ten Principles for Good Design][good-design] for
    visual design and structure.
*   Agents MAY consult [10 Usability Heuristics for User Interface
    Design][usability-heuristics] for interactive behavior and usability.

## Markup and accessibility

*   Markup SHOULD use semantic elements and avoid generic containers, such as
    `<div>` and `<span>`, when a semantic element exists.
*   Accessible markup and dynamic states SHOULD adhere to [W3C Web
    Accessibility Initiative Accessible Rich Internet Applications
    (WAI-ARIA)][wai-aria] when native semantic elements are insufficient.
*   Interfaces MUST conform to [W3C Web Content Accessibility Guidelines
    (WCAG) 2.2][wcag-2.2] Level AA and MAY meet Level AAA criteria where
    feasible.

## Color

*   When agents derive or mix colors, they SHOULD use `oklch` for palette
    derivation and interpolation, and `srgb` for optical alpha blending.

[good-design]: https://www.vitsoe.com/us/about/good-design
[usability-heuristics]: https://www.nngroup.com/articles/ten-usability-heuristics/
[wai-aria]: https://www.w3.org/TR/wai-aria/
[wcag-2.2]: https://www.w3.org/TR/WCAG22/
