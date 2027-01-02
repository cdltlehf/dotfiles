---
name: agy-log-analysis
description: Analyze exported Antigravity transcript archives for metacognition, over-reliance risks, recurring command patterns to skillize, and emergent paradigm or layer shifts (LLM -> Harness -> Proactive agent, Toolcall -> MCP -> A2A -> Orchestrator, Prompt Engineering -> Skillize). Use whenever reviewing agent usage logs, deciding what to turn into a skill or CLI tool, or planning vendor-agnostic migration toward tools like PI.
---

# Antigravity Log Analysis

Analyze raw exported `transcript.jsonl` archives (produced by `agy-log-export`)
without coupling the analysis to Antigravity itself.

## Step 1: Deterministic stats

Run the bundled stdlib-only summarizer first to ground observations in counts
instead of guessing from memory:

```bash
python3 scripts/summarize_logs.py /path/to/antigravity-transcripts.zip --top 30
```

It accepts either a `.zip` archive or a directory containing `transcript.jsonl`
files and outputs JSON with session counts, user-message counts, token totals,
tool usage counts, skill load counts, and top recurring user-request openings.

## Step 2: Interpret along four axes

Evaluate the stats and sampled conversations against:

1.  **Metacognition and over-reliance:** where did the user delegate judgment
    or verification that they should own? Which multi-turn loops came from
    patching agent mistakes rather than fixing the underlying tool, test, or
    specification?
2.  **Recurring patterns to the right layer:** assign each repeated pattern to
    the lowest-debt layer: deterministic script or CLI tool (no LLM needed),
    reusable `SKILL.md` (judgment plus thin instructions), or multi-step
    workflow or orchestrator (coordinating independent roles).
3.  **Emergent layer or paradigm shifts:** spot features or prompts that flare
    up briefly and then collapse into a higher abstraction (analogous to `Plan`
    mode). Check movement along `LLM -> Harness -> Proactive agent`,
    `Toolcall -> MCP -> A2A -> Orchestrator`, and
    `Prompt Engineering -> Skillize`.
4.  **Vendor-agnostic migration:** propose concrete moves that live outside
    Antigravity (for example, adding a `subtask` command to PI, standard
    `SKILL.md`, or standalone CLI tools).

## Report structure

1. **Summary metrics:** sessions, messages, top tools, top skills
2. **Over-reliance or friction signals:** with concrete examples
3. **Skillize or toolize candidates:** ranked, with target layer
4. **Paradigm-shift signals:** observed transitions vs noise
5. **Vendor-agnostic next actions:** 3-5 concrete changes
