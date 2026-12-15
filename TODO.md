# TODO

## Web style sheet

Branch `feature/web-style-templates`. Render `xdg-templates-dir/web/test.html`
from `scripts/web-test-page`, at 320px and 1440px wide, to check each change.

*   Review [ADR 0032](docs/decisions/0032-follow-web-defaults-then-latex-in-web-style-sheet.md),
    which is `proposed`. Confirm that headings take the HTML Standard sizes,
    2em to 0.67em, then set it to `accepted`.
*   Apply ADR 0032 to `xdg-templates-dir/web/style.css`:
    * Heading sizes and margins from the HTML Standard rendering section.
    * `p`, `ul`, and `ol` margins of 1em.
    * No rule between sections: drop `main > section + section`.
*   Fix `style.css` defects found by rendering:
    *   Long URLs overflow at 320px; add `overflow-wrap` next to the
        `:lang(ko)` `word-break: keep-all`.
    *   `th, td { text-align: left }` overrides the `align` attribute that
        GitHub and cmark-gfm emit for table columns.
    *   `details > :not(summary)` boxes each child of `details` separately.
    *   `img { display: block }` stacks inline images such as badges.
    *   The reduced-motion `transform: none` stops the `details` marker from
        turning, so the open state no longer shows.
    *   `details > summary > code` truncates with an ellipsis; the base style
        sheet should not cut content.
*   Decide on the remaining app-like rules: `fieldset` flex, small gray `dt`
    and `summary`, unstyled `<button>` without `type`, and color-only
    `aria-pressed`.
*   Check the custom checkbox under `forced-colors`, and the spacing and
    cursor of task-list checkboxes.
*   Limit `break-inside: avoid` in print to short blocks; long tables and code
    blocks leave a blank page.
*   Consider moving the test page download into
    `scripts/setup.d/10-templates.sh`, next to the MADR download, and adding
    the rendered GFM page from `sindresorhus/github-markdown-css`
    `index.html` after removing its style sheets and the fork ribbon.
