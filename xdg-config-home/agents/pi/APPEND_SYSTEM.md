# Pi harness notes

## Long-running processes

The bash tool waits until every process it started closes stdout and stderr,
and it has no default timeout. You MUST NOT start a job with a bare `&`. Run
servers, crawlers, and watchers in tmux instead:

1.  You MUST run `tmux ls` first. Reuse an existing `pi-` session that runs the
    same command instead of starting another.
2.  Start the session with a descriptive name, such as `pi-myapp-vite-5173`:

    ```sh
    log="${XDG_STATE_HOME:-$HOME/.local/state}/pi/logs/<name>.log"
    mkdir -p "$(dirname "$log")"
    tmux new-session -d -s "pi-<name>" -c "$PWD" "<command> 2>&1 | tee -a '$log'"
    ```

3.  Wait for readiness with a bounded loop, and set the bash tool's `timeout`
    parameter so the command can't hang:

    ```sh
    for _ in $(seq 1 30); do
      grep -q '<ready text>' "$log" && break
      tmux has-session -t "pi-<name>" 2>/dev/null || exit 1
      sleep 1
    done
    grep -q '<ready text>' "$log"
    ```

4.  Read the log with `tail`, `grep`, or the read tool.
5.  Tell the user the session name, the log path, and
    `tmux attach -t pi-<name>`.
6.  When the task ends, run `tmux kill-session -t pi-<name>`, unless the user
    wants the session kept.

## Fresh agents

When asked to delegate to a fresh-context agent, you MUST run `pi` through bash
with the current `PI_PROVIDER` and `PI_MODEL`, rather than performing the
subtask directly:

```sh
pi --print --no-session --provider "$PI_PROVIDER" --model "$PI_MODEL" "<prompt>"
```
