#!/bin/sh
# Install ash's non-interactive shims and environment. Idempotent; it never
# touches a browser, credentials, or any shell other than this user's dotfiles.
set -eu

_ash_src=$0
while [ -L "$_ash_src" ]; do
  _ash_dir=$(CDPATH= cd -- "$(dirname -- "$_ash_src")" && pwd)
  _ash_target=$(readlink "$_ash_src")
  case "$_ash_target" in
    /*) _ash_src=$_ash_target ;;
    *) _ash_src=$_ash_dir/$_ash_target ;;
  esac
done
_ash_root=$(CDPATH= cd -- "$(dirname -- "$_ash_src")/.." && pwd)

mkdir -p "$HOME/.local/bin" "$HOME/.config/ash" "$HOME/.ssh"
ln -sf "$_ash_root/bin/ash-ask" "$HOME/.local/bin/ash-ask"
ln -sf "$_ash_root/bin/ash-run" "$HOME/.local/bin/ash-run"

ENV="$HOME/.config/ash/env"
if [ ! -f "$ENV" ]; then
  cat > "$ENV" <<EOF
# Written by ash-install.sh. Inline exports still win over these defaults.
export ASH_ROOT="$_ash_root"
export ASH_AGENT_ENABLED="\${ASH_AGENT_ENABLED:-1}"
export ASH_SESSION="\${ASH_SESSION:-ash-ni-\$(date +%Y%m%d)}"
export ASH_LEVEL="\${ASH_LEVEL:-L1}"
EOF
fi

BENV="$HOME/.config/ash/bash-env.sh"
cat > "$BENV" <<EOF
# Written by ash-install.sh. Read by non-interactive bash via BASH_ENV.
. "$_ash_root/config/ash-bash-env.sh"
EOF

printf 'BASH_ENV=%s\n' "$BENV" > "$HOME/.ssh/environment"
chmod 600 "$HOME/.ssh/environment"

# LEGACY phase-1 stock hooks (zsh/ash.zsh). The zsh fork's native integration
# lives in ash/ash.zsh and is sourced from ~/.zshrc instead (see README.md).
ZSHENV="$HOME/.zshenv"
if ! grep -q 'ash.zsh' "$ZSHENV" 2>/dev/null; then
  printf '\n[ -f "%s/zsh/ash.zsh" ] && . "%s/zsh/ash.zsh"\n' \
    "$_ash_root" "$_ash_root" >> "$ZSHENV"
fi

echo "ash shims installed in $HOME/.local/bin"
echo "Set PermitUserEnvironment yes in sshd_config to enable plain-SSH command logging."
