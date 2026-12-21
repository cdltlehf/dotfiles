# TODO

*   Consider adding [OpenSSF Scorecard](https://github.com/ossf/scorecard)
    (`aqua:ossf/scorecard`) to the mise configuration, to check the
    Branch-Protection tiers that the `github-branch-protection` skill
    proposes.
*   Set up this repository with the `git-setup` skill: restore `.gitflow`
    with the `github` preset for branch commands only, remove the stale
    `gitflow.*` entries for deleted branches, move the trunk-based statement
    from `AGENTS.md` to `CONTRIBUTING.md`, and supersede ADR 0036, which says
    `.gitflow` is removed, and ADR 0035, which describes the removed
    `git-branching` skill.
*   Decide whether the template `AGENTS.md` still needs its line on following
    the project's branching model.
*   Remove rules that restate defaults from the `git-archaeology`,
    `pydantic`, and `fastapi` skills.
*   Decide whether the global code smell check covers whole changes rather
    than changed lines.
