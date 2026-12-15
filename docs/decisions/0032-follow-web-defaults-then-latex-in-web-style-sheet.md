---
status: accepted
date: 2026-12-15
---

# Follow LaTeX typography and WCAG monochrome controls in the web style sheet

## Context and Problem Statement

`xdg-templates-dir/web/style.css` is the base style sheet for HTML pages and Markdown converted to HTML.
Following the HTML Standard's heading defaults forced `h5` (`0.83em`) and `h6` (`0.67em`) below body size and overly constrained visual refinements for custom form controls, rules, and spacing.
Which conventions should anchor the base style sheet without over-constraining craft?

## Considered Options

* Follow the rendering section of the HTML Standard strictly for headings and controls.
* Anchor typography and tables in LaTeX (`latex.css` and `booktabs`), colors in Modus / WCAG 2.2 AA/AAA, and keep form controls as 0px monochrome custom elements.

## Decision Outcome

Chosen option: "Anchor typography and tables in LaTeX (`latex.css` and `booktabs`), colors in Modus / WCAG 2.2 AA/AAA, and keep form controls as 0px monochrome custom elements."

* Headings (`h1`–`h6`) follow `latex.css` (`2.5rem`, `1.7rem`, `1.4rem`, `1.2rem`, `1rem`, `1rem` italic normal weight) so no heading shrinks below body text.
* Paragraphs are separated by space and not indented, as in HTML defaults and the LaTeX `parskip` package; text width stays within WCAG 2.2 SC 1.4.8 (`65ch`).
* Tables use `booktabs` rules (`thead`/`tbody`/`tfoot`), and ordered lists use hierarchical `1.` / `1.1.` numbering.
* Palette tokens trace to Modus Themes (`--subtle` >= 7:1 AAA, `--border` >= 3:1 AA 1.4.11) with pure `#ffffff` / `#000000` surfaces and custom 0px monochrome controls (`forced-colors: active` and `prefers-reduced-motion: reduce` respected).

### Consequences

* Good, because headings remain readable down to `h6` and match the LaTeX document aesthetic.
* Good, because visual craft decisions (spacing, control borders, indicators) can evolve without fighting browser UA defaults.
* Revisit if `latex.css` or WCAG 2.2 contrast requirements change.
