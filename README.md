# ash

ash is zsh, unchanged except where agentic behaviour is displayed. This
repository is a first-class fork of zsh: the zsh source tree lives at the root
(`Src/`, `Test/`, `Doc/`, `configure`), and the agentic loop lives in `src/`.
There is no separate fork repository.

## Quickstart

Build and start the shell from the repository root:

```sh
./configure && make
./Src/zsh -i
```

From that same directory, point ash at this checkout and opt in from `~/.zshrc`:

```sh
export ASH_ROOT="$PWD"           # this checkout
export ASH_ZSH_ROOT="$ASH_ROOT"  # same repo, for older configs
export ASH_AGENT_ENABLED=1
source "$ASH_ZSH_ROOT/ash/ash.zsh"
```

Put this five-line `.ashrc` in `~/.ashrc` (or `./.ashrc` for one project):

```sh
ash_provider "opencode"
ash_model "opencode-go/hy4-flash#high"
ash_level L1
ash_turns 2
# ash_debug on
```

`ASH_ROOT` holds the policy and agent Python code; `ASH_ZSH_ROOT` finds the
widgets. Both are set above, so the snippet stands on its own. See
`README.ash.md` and `docs/zsh-fork.md` for the full integration detail.

## Normal display

Ask a question at the prompt. The shell shows the commands it ran as `> `
lines, then one short final answer:

```
> find . -name '*.py' | wc -l
> git status --short
37 Python files, and the tree is clean.
```

## Status

The agentic loop is Python during this transition; porting it to pure C with
multiple providers and an embedded router model is the next phase.
