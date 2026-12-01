# ash v1 release (superseded)

**This file records the original v1 planning scope. It is not current.** The
shipped beta is `v0.1.1-beta` in [docs/release-beta.md](release-beta.md), which
supersedes `v0.1.0-beta` and includes full autonomous execution at L1+. Use the
beta notes as the install and behaviour guide.

## Original v1 scope (historical)

- Local router: hybrid (classical plus tiny) or char-CNN, trained on
  source-labeled agent inputs.
- Structured transcript sink through stock zsh `preexec`/`precmd` hooks.
- Reply-only agent loop with bounded redacted context and one provider call.
- Pure propose policy gate: `allow` / `confirm` / `deny`. This was propose-only
  in the original plan. The current beta executes every admitted proposal at
  L1+ with no confirmation step; `deny` and L0 block execution.
- Opaque interactive-program events: start/end only, no terminal bytes.
- Offline e2e unexpected-behaviour harness.

## Original gates (historical)

Eval false positives 0.36%, probe false positives 0.41%, eval recall 86.55%,
honest recall 69.88%. All local and CPU-only; the router sees accepted lines,
not keystrokes. These gates still hold in the beta and are sourced in
`docs/release-beta.md`.

## Original install note (historical)

The plan was to source `zsh/ash.zsh` from `~/.zshrc` and set
`ASH_AGENT_ENABLED=1` to expose the explicit `ash-ask <text>` function, with
shell-only observability by default. Both install paths, including the
`ash-zsh` fork and the plain-SSH shims, are documented in the
[README](../README.md) and `docs/shell.md`.

## Original rollback note (historical)

Setting `ASH_LEVEL=L0` turns the router off and denies every proposal; every
line stays in the shell. Removing the `source` line stops transcript events.
The current beta adds the `ASH_AGENT_ENABLED` gate and fork-specific rollback
steps; see the rollback section of `docs/release-beta.md`.
