#!/usr/bin/env python3
# SPDX-License-Identifier: Beerware
"""Export Antigravity transcripts into a redacted, compressed zip archive."""

import argparse
import pathlib
import re
import zipfile

_SECRET_PATTERN = re.compile(
    r"(AIza[0-9A-Za-z_-]{35}"
    r"|sk-[A-Za-z0-9]{20,}"
    r"|gh[pousr]_[A-Za-z0-9]{30,}"
    r"|xox[baprs]-[A-Za-z0-9-]{10,}"
    r"|AKIA[0-9A-Z]{16})",
)


def export_logs(
    source_dir: pathlib.Path,
    output_zip: pathlib.Path,
    *,
    include_full: bool = False,
) -> tuple[int, int, float]:
    """Archive matching transcripts with secret redaction."""
    names = ["transcript.jsonl"]
    if include_full:
        names.append("transcript_full.jsonl")

    files: list[pathlib.Path] = []
    for name in names:
        files.extend(
            sorted(source_dir.glob(f"*/.system_generated/logs/{name}")),
        )

    output_zip.parent.mkdir(parents=True, exist_ok=True)
    redacted_total = 0
    with zipfile.ZipFile(
        output_zip,
        "w",
        compression=zipfile.ZIP_DEFLATED,
        compresslevel=6,
    ) as archive:
        for path in files:
            text = path.read_text(errors="replace")
            text, count = _SECRET_PATTERN.subn("[REDACTED]", text)
            redacted_total += count
            conv_id = path.parents[2].name
            archive.writestr(f"{conv_id}/{path.name}", text)

    size_mb = output_zip.stat().st_size / (1024 * 1024)
    return len(files), redacted_total, size_mb


def main() -> int:
    """Parse CLI arguments and run the export."""
    parser = argparse.ArgumentParser(
        description="Export Antigravity transcripts to a redacted zip archive.",
    )
    parser.add_argument(
        "--source-dir",
        type=pathlib.Path,
        default=pathlib.Path.home() / ".gemini/antigravity-cli/brain",
    )
    parser.add_argument(
        "--output",
        type=pathlib.Path,
        required=True,
    )
    parser.add_argument(
        "--include-full",
        action="store_true",
        help="Include transcript_full.jsonl alongside transcript.jsonl.",
    )
    args = parser.parse_args()
    count, redacted, size_mb = export_logs(
        args.source_dir,
        args.output,
        include_full=args.include_full,
    )
    print(
        f"wrote={args.output} files={count} "
        f"redacted={redacted} size_mb={size_mb:.2f}",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
