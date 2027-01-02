---
name: agy-log-export
description: Export local Antigravity conversation transcripts into a secret-redacted, compressed zip archive for offline backup or external analysis (for example, uploading to Google Drive for a Gemini session). Use whenever the user asks to export, dump, archive, redact, or share Antigravity usage logs or history.
---

# Antigravity Log Export

Collect raw Antigravity `transcript.jsonl` files from the local brain directory,
redact common secret patterns without printing matched values, and write a
compressed zip archive.

## Usage

Run the bundled stdlib-only script:

```bash
python3 scripts/export_agy_logs.py \
  --output "$HOME/Library/CloudStorage/GoogleDrive-<account>/My Drive/antigravity-history/antigravity-transcripts-$(date +%Y%m%d).zip"
```

Options:

* `--source-dir PATH`: Override the default `~/.gemini/antigravity-cli/brain`.
* `--output PATH`: Output zip file path (parent directories are created).
* `--include-full`: Also include `transcript_full.jsonl` files.

## Notes

*   Output contains `<conversation-id>/transcript.jsonl` entries so the archive
  stays portable and vendor-neutral for downstream analysis tools.
*   Secret matching only reports a redaction count; never print matched tokens.
*   Keep analysis separate (use `agy-log-analysis` on the exported archive).
