---
status: accepted
date: 2026-12-15
---

# Follow web defaults, then LaTeX, in the web style sheet

## Context and Problem Statement

`xdg-templates-dir/web/style.css` is the default style sheet for HTML pages and for Markdown converted to HTML.
Its sizes and spacing were chosen rule by rule, and its tables already follow booktabs.
Which typographic conventions does it follow, and which wins when they disagree?

## Considered Options

* Choose values rule by rule.
* Follow the LaTeX `article` class throughout.
* Follow the rendering section of the HTML Standard, and LaTeX conventions where it is silent.

## Decision Outcome

Chosen option: "Follow the rendering section of the HTML Standard, and LaTeX conventions where it is silent," because authors and other style sheets expect the browser defaults, while LaTeX has settled conventions for what browsers leave unstyled.

* Headings keep the sizes and margins of the HTML Standard.
* Paragraphs are separated by space and not indented, as in the HTML Standard and the LaTeX `parskip` package.
* Tables use booktabs rules: a heavy top and bottom rule, a light rule under the head, and no vertical rules.
* Rules under the page header and over the footer span the text width, as the page-head rule does in LaTeX.
* Sections have no rule between them; their headings separate them.
* The text width stays within WCAG 2.2 success criterion 1.4.8.

### Consequences

* Good, because each value traces to a source instead of a preference.
* Good, because pages without this style sheet keep the same heading hierarchy.
* Bad, because a width set in `ch` holds about 45 Hangul characters, more than the 40 that 1.4.8 allows for CJK text.
* Revisit when the rendering section of the HTML Standard changes its heading or paragraph defaults.
