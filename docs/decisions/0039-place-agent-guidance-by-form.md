---
status: accepted
date: 2027-01-02
---

# Place agent guidance by form

## Context and Problem Statement

Previously, this decision covered only `AGENTS.md` and skills.
It was revised on 2027-01-02 to add a declarative `WORKFLOW.md` layer after decoupling reusable A2A agents from downstream multi-agent workflows.

Claude Code, Antigravity, Codex, and Pi load `AGENTS.md` into every session, but load a skill's body only when the model picks the skill.
Codex lists only skill names, and model-picked skills can be missed: in [Vercel's evals](https://vercel.com/blog/agents-md-outperforms-skills-in-our-agent-evals), agents never invoked the skill in 56% of cases.
The `git-branching` skill mixed branching models with git-flow-next commands, cleanup, and setup, and the skills copied official examples and restated defaults.
What belongs in `AGENTS.md`, what belongs in a skill, and what should a skill contain?

## Considered Options

* Place guidance by domain: language- and tool-specific rules go to skills.
* Place guidance by form: one-line rules stay in `AGENTS.md`, procedures and references go to skills.
* Place guidance by size alone.

## Decision Outcome

Chosen option: "Place guidance by form," because practitioners such as [Next.js](https://github.com/vercel/next.js/blob/canary/.agents/skills/README.md) keep one-line rules in the always-loaded file and use skills for procedures, references, and tool workflows, and moving a one-line rule into a skill only adds a step that can be missed.

* One-line rules and guardrails that apply across a project's tasks stay in `AGENTS.md`, even when they are language- or tool-specific.
* Procedures, reference material, and tool guides go into skills; a tool guide may hold one-line rules for that tool.
* Each `AGENTS.md` stays within 200 lines, as [Claude Code](https://code.claude.com/docs/en/memory.md) recommends.
  Over that budget, the least general lines move out first.
* A skill has one trigger, and does not mix a tool-neutral practice with one tool's commands; each tool gets its own skill, and the practice names it.
* A skill is self-contained: it names other skills but does not rely on their content or on `AGENTS.md`, and it keeps its own confirmations before side effects.
* Only the global `AGENTS.md`, which installs with the skills, names skills; project `AGENTS.md` files and templates don't, because they can't assume a skill is installed, so their rules stand alone.
* A rule names its standard with one line per document.
  It names a part of the standard only when the standard offers levels or options, such as WCAG Level AA, or when it stresses a rule that no tool can enforce and agents often break, such as importing only modules in Python.
* When a skill differs from mainstream practice, the skill states the choice: first the tool's official documentation, then guides from large organizations, then common practice in widely used projects.
  Skills omit what their sources already say, and do not require agents to read the linked sources.
* Skills link to official examples instead of copying them, and keep an example only when the official documentation lacks an easy-to-find equivalent.
* Multi-agent orchestration rules that coordinate multiple agents or rooms live in a declarative `WORKFLOW.md` rather than in individual agent configs or skills.
* `WORKFLOW.md` keeps its root front matter minimal and portable (`name`, `description`, and optional typed `inputs`) and keeps its Markdown body to shared participant instructions without magic control-flow headings such as `## Router`, following the disciplined scope of [Agent Skills](https://agentskills.io/specification.md).
* Runtime-specific scheduling policies (such as turn modes, wake modes, loop bounds using `null` or omission rather than `0`, and separate router prompt files) live under a namespaced `extensions.<runtime>` block instead of root keys, rather than copying a single orchestrator's schema such as [OpenAI Symphony](https://github.com/openai/symphony/blob/main/SPEC.md) verbatim at the root.
* Tool permissions and credentials stay in A2A/MCP configs and environment variables, never in `WORKFLOW.md`.

Applying this split `pydantic-settings` from `pydantic`, and replaced `git-branching` with `git-setup`, `git-flow-next`, and `git-branch-cleanup`.

### Consequences

* Good, because each description names its task, and a tool change touches only that tool's skill.
* Good, because rules that every session needs never depend on a skill being picked.
* Bad, because templates carry language-specific lines that some projects don't use.
* Bad, because projects used without these skills get the rules but not the procedures.

## More Information

Revisit this decision if a supported harness changes how it loads `AGENTS.md` or skills, or if evals show model-picked skills load reliably.
