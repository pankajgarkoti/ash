#!/bin/sh
# Smoke test for install.sh using a local stub GitHub release server.
# Verifies asset download, checksum, zsh checks, conflict handling, PATH hint,
# idempotency, and that no system shell or login shell configuration changes.
set -eu

root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
installer=$root/install.sh
work=$(mktemp -d "${TMPDIR:-/tmp}/ash-install-smoke.XXXXXX")
tag=v0.1.1-beta
asset=ash-linux-x86_64
server_pid=''

fail() { printf 'FAIL: %s\n' "$*" >&2; exit 1; }
cleanup() {
  [ -z "$server_pid" ] || kill "$server_pid" 2>/dev/null || true
  rm -rf "$work"
}
trap cleanup EXIT

# Stub release binary: enough zsh behaviour to pass the installer's checks.
mkdir -p "$work/www/releases/download/$tag"
cat > "$work/www/releases/download/$tag/$asset" <<'EOF'
#!/bin/sh
case "$1" in
  --version) printf 'zsh 5.9.999.3-test (ash stub)\n'; exit 0 ;;
esac
if [ "$1" = '-f' ] && [ "$2" = '-c' ]; then
  case "$3" in
    *'a=(one two)'*) printf 'two\n' ;;
    *) printf 'zsh-ok\n' ;;
  esac
  exit 0
fi
printf 'zsh stub\n'
EOF
chmod 755 "$work/www/releases/download/$tag/$asset"
sha256sum "$work/www/releases/download/$tag/$asset" | awk '{print $1}' \
  > "$work/www/releases/download/$tag/$asset.sha256"
good_sum=$(cat "$work/www/releases/download/$tag/$asset.sha256")

# Non-zsh occupant and zsh occupant fixtures for conflict handling.
cat > "$work/busybox-ash" <<'EOF'
#!/bin/sh
printf 'BusyBox v1.36.1 (2026-01-01) multi-call binary.\n'
EOF
cp "$work/www/releases/download/$tag/$asset" "$work/zsh-ash"
printf '# a different zsh binary\n' >> "$work/zsh-ash"

port=$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1]); s.close()')
python3 -m http.server "$port" --bind 127.0.0.1 --directory "$work/www" \
  >"$work/server.log" 2>&1 &
server_pid=$!
tries=0
until curl -fsS "http://127.0.0.1:$port/releases/download/$tag/$asset.sha256" >/dev/null 2>&1; do
  tries=$((tries + 1))
  [ "$tries" -lt 10 ] || { cat "$work/server.log" >&2; fail 'stub server did not start'; }
  sleep 1
done

run_installer() {
  run_home=$1
  shift
  HOME="$run_home" \
  PATH='/usr/sbin:/usr/bin:/sbin:/bin' \
  ASH_INSTALL_TAG="$tag" \
  ASH_INSTALL_DOWNLOAD_BASE="http://127.0.0.1:$port/releases/download" \
  sh "$installer" "$@"
}

assert_has() {
  case "$1" in
    *"$2"*) ;;
    *) fail "expected output to contain: $2" ;;
  esac
}

shells_before=$(sha256sum /etc/shells 2>/dev/null || true)
passwd_before=$(getent passwd "$(id -un)" || true)
system_ash_before=$(sha256sum /bin/ash /usr/bin/ash 2>/dev/null || true)

# 1. Fresh user-level install.
home1=$work/home1
mkdir -p "$home1"
out=$(run_installer "$home1" 2>&1) || fail 'fresh install exited non-zero'
printf '%s\n' "$out"
assert_has "$out" 'SHA-256 checksum verified'
assert_has "$out" 'verified zsh binary'
assert_has "$out" 'verified basic zsh syntax'
assert_has "$out" 'ash installed at'
assert_has "$out" 'not on your PATH'
[ -x "$home1/.local/bin/ash" ] || fail 'installed file is not executable'
"$home1/.local/bin/ash" --version
ver=$("$home1/.local/bin/ash" -f -c 'a=(one two); print -r -- ${a[2]}')
[ "$ver" = 'two' ] || fail "zsh array test returned '$ver'"
sum1=$(sha256sum "$home1/.local/bin/ash" | awk '{print $1}')
[ "$sum1" = "$good_sum" ] || fail 'installed bytes differ from downloaded binary'
printf 'files created under HOME: '; find "$home1" -type f -print

# 2. Idempotent re-run: same binary, no second install.
out=$(run_installer "$home1" 2>&1) || fail 're-run exited non-zero'
printf '%s\n' "$out"
assert_has "$out" 'already installed at'
assert_has "$out" 'nothing changed'
[ "$(sha256sum "$home1/.local/bin/ash" | awk '{print $1}')" = "$good_sum" ] \
  || fail 're-run changed the installed binary'

# 3. Checksum mismatch must fail and leave no binary behind.
home2=$work/home2
mkdir -p "$home2"
printf '%064d\n' 0 > "$work/www/releases/download/$tag/$asset.sha256"
if out=$(run_installer "$home2" 2>&1); then
  fail 'bad checksum was accepted'
fi
printf '%s\n' "$out"
assert_has "$out" 'SHA-256 mismatch'
[ ! -e "$home2/.local/bin/ash" ] || fail 'bad checksum installed a binary'
printf '%s\n' "$good_sum" > "$work/www/releases/download/$tag/$asset.sha256"

# 4. Writable system bin with non-zsh ash: replace it and report.
sys1=$work/sys1
mkdir -p "$sys1"
cp "$work/busybox-ash" "$sys1/ash"
chmod 755 "$sys1/ash"
home3=$work/home3
mkdir -p "$home3"
out=$(HOME="$home3" PATH='/usr/sbin:/usr/bin:/sbin:/bin' \
  ASH_INSTALL_SYSTEM_BINS="$sys1" ASH_INSTALL_BIN_DIR="$home3/.local/bin" \
  ASH_INSTALL_TAG="$tag" ASH_INSTALL_DOWNLOAD_BASE="http://127.0.0.1:$port/releases/download" \
  sh "$installer" 2>&1) || fail 'system bin install failed'
printf '%s\n' "$out"
assert_has "$out" 'replacing non-zsh'
assert_has "$out" "$sys1/ash (writable system bin)"
[ -x "$sys1/ash" ] || fail 'system bin binary is not executable'
[ "$(sha256sum "$sys1/ash" | awk '{print $1}')" = "$good_sum" ] \
  || fail 'system bin binary is not the downloaded binary'
[ ! -e "$home3/.local/bin/ash" ] || fail 'user bin was used despite writable system bin'

# 5. System zsh binary at the target: skip it, install to user bin instead.
sys2=$work/sys2
mkdir -p "$sys2"
cp "$work/zsh-ash" "$sys2/ash"
chmod 755 "$sys2/ash"
zsh_sum_before=$(sha256sum "$sys2/ash" | awk '{print $1}')
home4=$work/home4
mkdir -p "$home4"
out=$(HOME="$home4" PATH='/usr/sbin:/usr/bin:/sbin:/bin' \
  ASH_INSTALL_SYSTEM_BINS="$sys2" ASH_INSTALL_BIN_DIR="$home4/.local/bin" \
  ASH_INSTALL_TAG="$tag" ASH_INSTALL_DOWNLOAD_BASE="http://127.0.0.1:$port/releases/download" \
  sh "$installer" 2>&1) || fail 'zsh-conflict install failed'
printf '%s\n' "$out"
assert_has "$out" 'existing zsh binary left untouched'
assert_has "$out" "$home4/.local/bin/ash"
[ "$(sha256sum "$sys2/ash" | awk '{print $1}')" = "$zsh_sum_before" ] \
  || fail 'existing zsh binary was modified'
[ -x "$home4/.local/bin/ash" ] || fail 'fallback user binary missing'

# 6. Unsupported architecture fails clearly and writes nothing.
home5=$work/home5
mkdir -p "$home5"
if out=$(HOME="$home5" PATH='/usr/sbin:/usr/bin:/sbin:/bin' \
  ASH_INSTALL_ARCH=mips ASH_INSTALL_SYSTEM_BINS='' \
  ASH_INSTALL_BIN_DIR="$home5/.local/bin" sh "$installer" 2>&1); then
  fail 'unsupported architecture was accepted'
fi
printf '%s\n' "$out"
assert_has "$out" 'unsupported architecture'
[ ! -e "$home5/.local/bin/ash" ] || fail 'unsupported arch installed a binary'

shells_after=$(sha256sum /etc/shells 2>/dev/null || true)
passwd_after=$(getent passwd "$(id -un)" || true)
system_ash_after=$(sha256sum /bin/ash /usr/bin/ash 2>/dev/null || true)
[ "$shells_before" = "$shells_after" ] || fail '/etc/shells changed'
[ "$passwd_before" = "$passwd_after" ] || fail 'login shell changed'
[ "$system_ash_before" = "$system_ash_after" ] || fail 'a system ash binary changed'
if [ -z "$system_ash_after" ]; then
  printf 'system paths unchanged: no /bin/ash or /usr/bin/ash present\n'
else
  printf 'system paths unchanged: %s\n' "$system_ash_after"
fi
printf 'PASS: all install.sh smoke checks\n'
