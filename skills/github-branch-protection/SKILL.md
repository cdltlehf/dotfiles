---
name: github-branch-protection
description: Protect a GitHub repository's base branches with rulesets. Use when asked to protect branches on GitHub.
---

# GitHub branch protection

1.  Ask whether the repository is personal or shared.
2.  Propose a ruleset on the base branches that meets [OpenSSF Scorecard
    Branch-Protection][scorecard] Tier 1 if personal, or Tier 2 if shared.
    Say that Tier 2 rejects local merges into base branches.
3.  Show the ruleset and ask the user before applying it through the
    [rulesets REST API][rulesets-api].

[scorecard]: https://github.com/ossf/scorecard/blob/main/docs/checks.md#branch-protection
[rulesets-api]: https://docs.github.com/en/rest/repos/rules#create-a-repository-ruleset
