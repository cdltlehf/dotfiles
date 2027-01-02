#!/usr/bin/env python3
# SPDX-License-Identifier: Beerware
"""Summarize exported transcript.jsonl archives into deterministic JSON."""

import argparse
import collections
from collections.abc import Iterable
import json
import pathlib
import re
import zipfile

_WS_RE = re.compile(r"\s+")
_SKILL_RE = re.compile(r"/skills/([^/\"' *]+)/SKILL\.md")


def _iter_texts(source: pathlib.Path) -> Iterable[str]:
    if source.is_file() and source.suffix == ".zip":
        with zipfile.ZipFile(source) as archive:
            for name in sorted(archive.namelist()):
                if name.endswith("transcript.jsonl"):
                    yield archive.read(name).decode("utf-8", errors="replace")
        return
    for path in sorted(source.rglob("transcript.jsonl")):
        yield path.read_text(errors="replace")


def _iter_records(raw: str) -> Iterable[dict[str, object]]:
    for raw_line in raw.splitlines():
        stripped = raw_line.strip()
        if not stripped:
            continue
        try:
            record = json.loads(stripped)
        except json.JSONDecodeError:
            continue
        if isinstance(record, dict):
            yield record


def _opening_phrase(text: str, words: int = 5) -> str:
    cleaned = _WS_RE.sub(" ", text).strip()
    if not cleaned:
        return ""
    return " ".join(cleaned.split(" ")[:words])


def _count_tool_calls(
    record: dict[str, object],
    session_key: str,
    tool_counts: collections.Counter[str],
    skill_counts: collections.Counter[str],
    skill_sessions: dict[str, set[str]],
) -> None:
    calls = record.get("tool_calls")
    if not isinstance(calls, list):
        return
    for call in calls:
        if not isinstance(call, dict) or not isinstance(call.get("name"), str):
            continue
        tool_counts[call["name"]] += 1
        args_text = json.dumps(call.get("args") or call.get("arguments") or "")
        for match in _SKILL_RE.finditer(args_text):
            skill = match.group(1)
            skill_counts[skill] += 1
            skill_sessions[skill].add(session_key)


def summarize(source: pathlib.Path, top_n: int) -> dict[str, object]:
    """Compute session, message, token, tool, skill, and opening counts."""
    sessions = 0
    user_messages = 0
    tokens = {"input": 0, "output": 0, "cache_read": 0}
    tool_counts: collections.Counter[str] = collections.Counter()
    skill_counts: collections.Counter[str] = collections.Counter()
    skill_sessions: dict[str, set[str]] = collections.defaultdict(set)
    openings: collections.Counter[str] = collections.Counter()

    for raw in _iter_texts(source):
        sessions += 1
        session_key = str(sessions)
        for record in _iter_records(raw):
            rec_type = record.get("type")
            content = record.get("content")
            if rec_type == "USER_INPUT" and isinstance(content, str):
                user_messages += 1
                if phrase := _opening_phrase(content):
                    openings[phrase] += 1
            elif rec_type == "PLANNER_RESPONSE":
                for src_key, dst_key in (
                    ("input_tokens", "input"),
                    ("output_tokens", "output"),
                    ("cache_read_tokens", "cache_read"),
                ):
                    val = record.get(src_key)
                    if isinstance(val, int):
                        tokens[dst_key] += val
                _count_tool_calls(
                    record,
                    session_key,
                    tool_counts,
                    skill_counts,
                    skill_sessions,
                )

    return {
        "sessions": sessions,
        "user_messages": user_messages,
        "tokens": tokens,
        "top_tools": tool_counts.most_common(top_n),
        "top_skills": [
            {
                "skill": skill,
                "reads": count,
                "sessions": len(skill_sessions[skill]),
            }
            for skill, count in skill_counts.most_common(top_n)
        ],
        "top_user_openings": openings.most_common(top_n),
    }


def main() -> int:
    """Parse CLI arguments and print JSON summary."""
    parser = argparse.ArgumentParser(
        description="Summarize exported transcript.jsonl archives.",
    )
    parser.add_argument("source", type=pathlib.Path)
    parser.add_argument("--top", type=int, default=20)
    args = parser.parse_args()
    print(
        json.dumps(
            summarize(args.source, args.top),
            ensure_ascii=False,
            indent=2,
        ),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
