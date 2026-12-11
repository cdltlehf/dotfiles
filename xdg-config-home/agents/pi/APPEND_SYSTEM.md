# Pi harness notes

## Long-running processes

The bash tool waits until every process it started closes stdout and stderr,
and it has no default timeout. Never start a job with a bare `&`. Run servers,
crawlers, and watchers in tmux instead:

1.  Run `tmux ls`. Reuse a `pi-` session that runs the same command instead of
    starting another.
2.  Start the session with a descriptive name, such as `pi-myapp-vite-5173`:

    ```sh
    log="${XDG_STATE_HOME:-$HOME/.local/state}/pi/logs/<name>.log"
    mkdir -p "$(dirname "$log")"
    tmux new-session -d -s "pi-<name>" -c "$PWD" "<command> 2>&1 | tee -a '$log'"
    ```

3.  Wait for readiness, and set the bash tool's `timeout` parameter:

    ```sh
    until grep -q '<ready text>' "$log"; do sleep 1; done
    ```

4.  Read the log with `tail`, `grep`, or the read tool.
5.  Tell the user the session name, the log path, and
    `tmux attach -t pi-<name>`.
6.  When the task ends, run `tmux kill-session -t pi-<name>`, unless the user
    wants the session kept.

## Fresh agents

For a fresh-context agent, run `pi --print --no-session "<prompt>"` through
bash.
