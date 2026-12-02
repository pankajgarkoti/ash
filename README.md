# ash

ash is zsh, unchanged except where agentic behaviour is displayed. This
repository is a first-class fork of zsh: the zsh source tree lives at the root
(`Src/`, `Test/`, `Doc/`, `configure`), and the agentic loop lives in `src/`.
There is no separate fork repository.

## Quickstart

```sh
./configure && make
./Src/zsh -i
```

Put this five-line `.ashrc` in `~/.ashrc` (or `./.ashrc` for one project):

```sh
ash_provider "opencode"
ash_model "opencode-go/glm-5.3#high"
ash_level L1
ash_turns 2
# ash_debug on
```

Then opt in and load the ZLE widgets from `~/.zshrc`:

```sh
export ASH_AGENT_ENABLED=1
source "$ASH_ZSH_ROOT/ash/ash.zsh"
```

`ASH_ROOT` and `ASH_ZSH_ROOT` both default to this repository. See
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

The agentic loop is Python during this transition. Porting it to pure C with
multiple providers, and embedding the router model in the binary, is the next
phase.
