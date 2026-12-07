#!/bin/sh
# Build one release asset from a buildable ash checkout. Used by CI on each
# native runner. Produces dist/ash-<os>-<arch> and its .sha256 file.
set -eu

out=${1:?usage: tools/build-release-asset.sh OUT_DIR}
root=${ASH_BUILD_ROOT:-$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)}

die() { printf 'build-release-asset: %s\n' "$*" >&2; exit 1; }

case "$(uname -s)" in
  Linux)  ash_os=linux ;;
  Darwin) ash_os=darwin ;;
  *) die "unsupported OS $(uname -s)" ;;
esac
case "$(uname -m)" in
  x86_64|amd64) ash_arch=x86_64 ;;
  aarch64)      ash_arch=aarch64 ;;
  arm64)        ash_arch=arm64 ;;
  *) die "unsupported architecture $(uname -m)" ;;
esac
asset="ash-$ash_os-$ash_arch"

[ -f "$root/configure" ] && [ -f "$root/Src/zsh.mdd" ] \
  || die "$root is not a buildable zsh fork checkout"
command -v cc >/dev/null 2>&1 || command -v gcc >/dev/null 2>&1 || die 'C compiler missing'
command -v make >/dev/null 2>&1 || die 'make missing'
command -v strip >/dev/null 2>&1 || die 'strip missing'

cd "$root"
./configure
make -j"${ASH_BUILD_JOBS:-2}"

bin="$root/Src/zsh"
[ -x "$bin" ] || die "no executable at $bin"
version=$("$bin" --version 2>&1 || true)
case "$version" in
  *zsh*|*Zsh*|*ZSH*) printf 'version: %s\n' "$version" ;;
  *) die "binary does not report a zsh version: $version" ;;
esac
array_test=$("$bin" -f -c 'a=(one two); print -r -- ${a[2]}' 2>/dev/null || true)
[ "$array_test" = 'two' ] || die "zsh array syntax check failed: '$array_test'"
builtin_test=$("$bin" -f -c 'whence -w ash-route' 2>/dev/null || true)
case "$builtin_test" in
  *builtin*) printf 'ash-route builtin: %s\n' "$builtin_test" ;;
  *) die "ash-route builtin missing: '$builtin_test'" ;;
esac

strip "$bin"
mkdir -p "$out"
cp "$bin" "$out/$asset"
chmod 755 "$out/$asset"
cd "$out"
if command -v sha256sum >/dev/null 2>&1; then
  sha256sum "$asset" > "$asset.sha256"
elif command -v shasum >/dev/null 2>&1; then
  shasum -a 256 "$asset" > "$asset.sha256"
else
  die 'no SHA-256 tool found'
fi
printf 'built %s (%s bytes)\n' "$asset" "$(wc -c < "$asset" | tr -d ' ')"
