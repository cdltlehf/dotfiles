---
name: context-efficient-research
description: Research online documentation and multi-page web sources without bloating the context window. Use when investigating technical docs, comparing references across multiple URLs, or fetching long pages where loading full raw text would waste context.
---

# Context-efficient research

Retrieve only the needed sections instead of loading full pages into context.

1.  Check for `llms.txt` or raw `.md` endpoints before fetching HTML.
2.  Apply the strongest available retrieval tier: semantic index query first,
    then local cache such as `$XDG_CACHE_HOME` with keyword search and bounded
    line reads, then bounded direct slices. Agents MUST NOT load full large
    documents when targeted retrieval suffices.
3.  Verify cache freshness when currency matters. If a page returns an empty JS
    shell or blocks access, switch fetch tools or report the block and URL.
