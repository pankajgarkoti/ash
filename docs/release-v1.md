# ash v1 release

## What ships

- Local router: hybrid (classical + tiny) OR char-CNN, trained on source-labeled agent inputs.
- Structured transcript sink through stock zsh `preexec`/`precmd` hooks.
- Reply-only agent loop with bounded redacted context and one provider call.
- Pure propose policy gate: `allow` / `confirm` / `deny`, no command execution.
- Opaque interactive-program events: start/end only, no terminal bytes.
- Offline e2e unexpected-behaviour harness.

## Gates

Eval FP 0.36%, probe FP 0.41%, eval recall 86.55%, honest recall 69.88%.
All local, CPU only. Router sees accepted lines, not keystrokes.

## Install

Source `zsh/ash.zsh` from `~/.zshrc`. Set `ASH_AGENT_ENABLED=1` to expose the
explicit `ash-ask <text>` function. Default is shell-only observability.

## Rollback

Set `ASH_LEVEL=L0`. The router is off and every line stays in the shell. No
agent call, no proposal, no state mutation. Remove the source line to stop
transcript events entirely.
