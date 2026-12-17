---
name: context-efficient-research
description: Research online documentation and multi-page web sources without bloating the context window. Use when investigating technical docs, comparing references across multiple URLs, or fetching long pages where loading full raw text would waste context.
---

# Context-efficient research

Retrieve only the needed sections instead of loading full pages into context.

1.  Check for `llms.txt` or raw `.md` endpoints before fetching HTML. Verify
    that the response is Markdown or plain text (not an HTML error page), and
    apply step 2 if the file is large.
2.  Apply the strongest available retrieval tier:
    1.  Query a dedicated documentation search or index tool when available.
    2.  Download large pages to `$XDG_CACHE_HOME` (or a scratch file) outside
        context, then use keyword search and bounded line reads.
    3.  Use range or section parameters when the fetch tool supports them.
    Agents MUST NOT load full large documents when targeted retrieval suffices.
3.  Verify cache freshness (for example via file `mtime` or re-fetching) when
    currency matters. If a page returns an empty JS shell or blocks access,
    switch fetch tools or report the block and URL.
