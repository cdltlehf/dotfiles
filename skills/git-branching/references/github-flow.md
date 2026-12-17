# GitHub flow

See [GitHub flow](https://docs.github.com/en/get-started/using-github/github-flow).

*   Agents MUST NOT commit directly on `main`. Each change starts on a branch
    from `main`: "Make a separate branch for each set of unrelated changes."
    Branch protection or a hook such as `no-commit-to-branch` often enforces
    this.
*   With git flow initialized, start branches through it and finish local
    merges through it, so the repository's flow hooks run:

    ```sh
    git flow feature start <name>     # from main
    git flow feature finish <name>    # local merge into main, delete branch
    ```

    Check `gitflow.*.finish.push` before running `finish`, and pass `--no-push`
    or ask the user if it pushes. For a pull request, push the branch and open
    the PR instead of running `finish`. Without git flow, follow the branch
    prefix that the repository already uses.
*   Before a branch lands, agents MUST ask the user whether it lands through a
    pull request or a local merge. The source lands changes through pull
    requests, and GitHub's "default merge method creates a merge commit"
    ([merge methods](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/configuring-pull-request-merges/about-merge-methods-on-github)).
