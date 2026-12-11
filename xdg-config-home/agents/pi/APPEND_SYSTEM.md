# Pi harness notes

## Long-running processes

The bash tool waits until every child closes stdout and stderr, with no default
timeout. You MUST NOT background a job with `&`. Run servers, crawlers, and
watchers in tmux:

1.  You MUST run `tmux ls` first and reuse an existing `pi-` session running
    the same command.
2.  Start a named session such as `pi-myapp-vite-5173`:

    ```sh
    log="${XDG_STATE_HOME:-$HOME/.local/state}/pi/logs/<name>.log"
    mkdir -p "$(dirname "$log")"
    tmux new-session -d -s "pi-<name>" -c "$PWD" "<command> 2>&1 | tee -a '$log'"
    ```

3.  Wait for readiness with a bounded loop:

    ```sh
    for _ in $(seq 1 30); do
      grep -q '<ready text>' "$log" && break
      tmux has-session -t "pi-<name>" 2>/dev/null || exit 1
      sleep 1
    done
    grep -q '<ready text>' "$log"
    ```

4.  Report the session name, log path, and `tmux attach -t pi-<name>`.
5.  Stop the session with `tmux kill-session -t pi-<name>` when the task ends,
    unless the user asks to keep it.

## Fresh agents

When asked to delegate to a fresh-context agent, you MUST invoke `pi` via bash
with the current `PI_PROVIDER` and `PI_MODEL`:

```sh
pi --print --no-session --provider "$PI_PROVIDER" --model "$PI_MODEL" "<prompt>"
```
