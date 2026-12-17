# GitHub flow

See [GitHub flow](https://docs.github.com/en/get-started/using-github/github-flow).

*   Agents MUST NOT commit directly on `main`. Each change starts on a branch
    from `main`: "Make a separate branch for each set of unrelated changes."
    Branch protection or a hook such as `no-commit-to-branch` often enforces
    this.
*   With git flow initialized, start and finish branches through it, so the
    repository's flow hooks run:

    ```sh
    git flow feature start <name>     # from main
    git flow feature finish <name>    # merge into main, delete the branch
    ```

    Without it, follow the branch prefix that the repository already uses.
*   Before a branch lands, agents MUST ask the user whether it lands through a
    pull request or a local merge. The source lands changes through pull
    requests, and GitHub's "default merge method creates a merge commit"
    ([merge methods](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/configuring-pull-request-merges/about-merge-methods-on-github)).
