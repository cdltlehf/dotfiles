---
name: git-archaeology
description: Trace introducing commits with git log and git blame before fixing defects or removing features. Use when investigating regressions, recurring bugs, or unexpected behavior, or when removing features, dead code, or configuration cleanly.
---

# Git archaeology

1.  If `git rev-parse --is-shallow-repository` prints `true`, ask before
    running `git fetch --unshallow`. If history stays truncated or gives no
    reason, agents MUST report the intent as unknown instead of blaming a
    graft commit.
2.  Trace the introducing and modifying commits, then inspect their messages
    and diff paths.
3.  For defects, fix the root cause shown by the traced commit and strengthen
    existing tests. For removals, verify no callers or dependents remain.
4.  Report each commit you relied on with its hash and subject.

```shell
git blame -w -C -C -M -L 10,20 -- <file>
git log -L 10,20:<file>
git log -S'<string>' --follow -- <file>
git log --follow -- <file>
git show <deletion-sha>^:<path>
```

## References

* [git-blame](https://git-scm.com/docs/git-blame)
