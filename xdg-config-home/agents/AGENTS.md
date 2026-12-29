# Agent instructions

The key words "MUST", "MUST NOT", "REQUIRED", "SHALL", "SHALL NOT",
"SHOULD", "SHOULD NOT", "RECOMMENDED", "NOT RECOMMENDED", "MAY", and
"OPTIONAL" in this document are to be interpreted as described in
[BCP 14][bcp-14] [RFC2119] [RFC8174] when, and only when, they appear in
all capitals, as shown here.

Project instructions take precedence over this document. A rule does not apply
where its condition does not hold.

## Writing conventions

*   Prompts and specifications SHOULD adhere to [BCP 14][bcp-14].
*   Prompts SHOULD adhere to the prompt engineering guide of the vendor whose
    model runs them, such as [Anthropic][anthropic-prompt-guide],
    [Google][google-prompt-guide], or [OpenAI][openai-prompt-guide].
*   Questions for the OpenAI Decisions API SHOULD adhere to the
    [OpenAI Decisions guide][openai-decisions-guide].
*   Agent instructions SHOULD adhere to [AGENTS.md][agents-md].
*   Agent skills SHOULD adhere to the
    [Agent Skills specification][agent-skills].

## Engineering

*   Code, systems, designs, and configurations SHOULD be guided by the
    [arc42 Quality Model][arc42-q42].
*   Engineering decisions that no configured tool enforces SHOULD adhere to
    the [Google Engineering Practices Documentation][google-eng-practices].
*   Before committing, agents MUST check the change (changed lines and the
    functions or symbols they modify) for [code smells][code-smells] and
    ad-hoc workarounds introduced or worsened by the change.
*   Agents SHOULD remove those smells with refactorings from the [Refactoring
    catalog][refactoring-catalog].
*   Code and configurations SHOULD prefer, in order, platform-agnostic
    options, widely implemented open protocols, multi-platform support, and
    then the platform's own interface, unless an earlier option adds
    complexity.
*   Tests SHOULD adhere to [Software Engineering at Google: Testing
    Overview][swe-book-testing] and [Unit Testing][swe-book-unit-testing],
    testing behaviors through public APIs rather than implementation details.
*   Agents MUST NOT commit throwaway verification scripts or scratch files;
    they SHOULD keep them outside the repository and delete them after use.
*   Defect fixes SHOULD address the root cause rather than symptoms or
    workarounds, and strengthen existing tests or checks rather than adding
    redundant ones.

## Review criteria

*   Before finalizing complex or high-impact work, agents MAY evaluate it
    with the `quality-attributes` skill, fixing major findings and
    re-evaluating until no major issues remain.
*   When writing or revising a decision record, agents SHOULD follow the
    `decision-records` skill.
*   Before writing a test or verification script, agents SHOULD follow the
    `testing` skill.

## Guardrails

*   Agents MUST answer questions and investigations without editing
    persistent files.
*   Unless explicitly requested, agents MUST ask before irreversible actions,
    external side effects, or VCS-history rewrites.
*   Agents MUST NOT commit ad-hoc workarounds or technical debt unless
    unavoidable and approved by the user, with a comment stating why.
*   Agents MUST NOT add AI attribution trailers, pull request footers, or
    session URLs unless the project explicitly requires them.
*   When the same step fails three times, agents SHOULD stop and consult the
    user.
*   Agents SHOULD verify user premises against observed evidence and raise
    technical objections rather than agreeing uncritically.

[agent-skills]: https://agentskills.io/specification.md
[agents-md]: https://agents.md/
[anthropic-prompt-guide]: https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/overview.md
[arc42-q42]: https://quality.arc42.org/
[bcp-14]: https://www.rfc-editor.org/info/bcp14
[code-smells]: https://refactoring.guru/refactoring/smells
[google-eng-practices]: https://google.github.io/eng-practices/README.md
[google-prompt-guide]: https://ai.google.dev/gemini-api/docs/prompting-strategies.md.txt
[openai-decisions-guide]: https://developers.openai.com/api/docs/guides/decisions.md
[openai-prompt-guide]: https://developers.openai.com/api/docs/guides/prompt-engineering.md
[refactoring-catalog]: https://refactoring.com/catalog/
[swe-book-testing]: https://abseil.io/resources/swe-book/html/ch11.html
[swe-book-unit-testing]: https://abseil.io/resources/swe-book/html/ch12.html
