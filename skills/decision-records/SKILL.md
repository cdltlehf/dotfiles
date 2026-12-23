---
name: decision-records
description: Write, revise, or merge architectural decision records in docs/decisions/ using MADR. Use when recording a new decision or changing, superseding, or consolidating an existing one.
---

# Decision records

Start from the [MADR][madr] template and keep only the sections the
decision needs. This skill differs from MADR in these ways:

1.  Revise a changed decision in place instead of superseding it, as
    [Google Cloud][gcloud] recommends: keep `status: accepted`, update
    `date`, and open Context with the previous decision and why it changed.
2.  To fold one record into another, merge its content, delete its file,
    and fix every link to it.
3.  Search `docs/decisions/` and the repository for links to every renamed
    or deleted record.
4.  Write one sentence per line. If the project's line-length lint rejects
    this, use MADR's `.markdownlint.yml` for the decisions directory.
5.  Describe files by their role. Name a path only when the path is the
    decision.
6.  Cite sources inline. Prefer official documentation, then guides from
    large organizations, then common practice in widely used projects.
7.  Run the project's configured hooks or linters on changed records.

[madr]: https://adr.github.io/madr/
[gcloud]: https://docs.cloud.google.com/architecture/architecture-decision-records
