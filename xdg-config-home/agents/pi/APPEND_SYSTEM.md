# Pi harness notes

## Long-running processes

The bash tool blocks until every child closes stdout and stderr, with no
default timeout. You MUST NOT background a job with `&`. Use tmux instead:

*   Check `tmux ls` first and reuse a matching `pi-` session, or start one:
    `tmux new-session -d -s "pi-<name>" -c "$PWD" "<command>"`
*   Read output: `tmux capture-pane -pt "pi-<name>" -S -100`
*   Stop when done: `tmux kill-session -t "pi-<name>"`, or report
    `tmux attach -t "pi-<name>"` if keeping it running.

## Fresh agents

For a fresh-context agent, you MUST run:

```sh
pi --print --no-session --provider "$PI_PROVIDER" --model "$PI_MODEL" "<prompt>"
```
