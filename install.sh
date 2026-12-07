#!/bin/sh
# One-line installer for ash: installs the zsh fork as `ash` without breaking
# an existing zsh binary or the user's login shell.
#
#   curl -fsSL https://raw.githubusercontent.com/pankajgarkoti/ash/master/install.sh | bash
#
# With `sudo bash` it uses the first writable system bin dir. Without sudo it
# installs under $HOME. It never calls sudo itself, never changes the login
# shell, /etc/shells or any rc file. A non-zsh `ash` at the target path (for
# example busybox ash) is replaced; an existing zsh binary is never touched.
#
# Overrides (for tests and maintainers):
#   ASH_INSTALL_REPO, ASH_INSTALL_TAG, ASH_INSTALL_API,
#   ASH_INSTALL_DOWNLOAD_BASE, ASH_INSTALL_SOURCE_BASE,
#   ASH_INSTALL_BIN_DIR, ASH_INSTALL_SYSTEM_BINS, ASH_INSTALL_DRY_RUN,
#   ASH_INSTALL_SOURCE, ASH_INSTALL_OS, ASH_INSTALL_ARCH,
#   ASH_INSTALL_SOURCE_FALLBACK
set -eu

ASH_REPO=${ASH_INSTALL_REPO:-pankajgarkoti/ash}
ASH_USER_BIN=${ASH_INSTALL_BIN_DIR:-$HOME/.local/bin}
ASH_SYSTEM_BINS=${ASH_INSTALL_SYSTEM_BINS:-/usr/local/bin /usr/bin /bin}
ASH_DRY_RUN=${ASH_INSTALL_DRY_RUN:-0}
ASH_FORCE_SOURCE=${ASH_INSTALL_SOURCE:-0}
ASH_TAG=${ASH_INSTALL_TAG:-}
ASH_API=${ASH_INSTALL_API:-https://api.github.com/repos/$ASH_REPO/releases/latest}
ASH_DOWNLOAD_BASE=${ASH_INSTALL_DOWNLOAD_BASE:-https://github.com/$ASH_REPO/releases/download}
ASH_SOURCE_BASE=${ASH_INSTALL_SOURCE_BASE:-https://github.com/$ASH_REPO/archive/refs}
ASH_SOURCE_FALLBACK=${ASH_INSTALL_SOURCE_FALLBACK:-master}

die() { printf 'ash install: %s\n' "$*" >&2; exit 1; }
note() { printf '%s\n' "$*"; }

command -v curl >/dev/null 2>&1 || die 'curl is required to download ash'

ash_file_sha() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$1" | awk '{print $1}'
  elif command -v shasum >/dev/null 2>&1; then
    shasum -a 256 "$1" | awk '{print $1}'
  else
    die 'no SHA-256 tool found (install sha256sum or shasum)'
  fi
}

# Platform detection is explicit: an unknown OS or CPU never gets a binary.
ASH_OS=${ASH_INSTALL_OS:-$(uname -s)}
case "$ASH_OS" in
  Linux)  ash_os=linux ;;
  Darwin) ash_os=darwin ;;
  *) die "unsupported OS '$ASH_OS'; supported: Linux and macOS" ;;
esac
ASH_CPU=${ASH_INSTALL_ARCH:-$(uname -m)}
case "$ash_os:$ASH_CPU" in
  linux:x86_64|linux:amd64) ash_arch=x86_64 ;;
  linux:aarch64)            ash_arch=aarch64 ;;
  darwin:x86_64)            ash_arch=x86_64 ;;
  darwin:arm64)             ash_arch=arm64 ;;
  *) die "unsupported architecture '$ASH_CPU' on $ASH_OS; supported: Linux x86_64/aarch64, macOS x86_64/arm64" ;;
esac

# Target state: 'free' means install here, 'blocked' means skip or stop.
ash_check_same=0
ash_downloaded_sha=''
ash_target_dir=''
ash_target_name=''
ash_target_path=''
ash_target_kind=''
ash_already=0
ash_same_path=''
ash_replace_path=''

ash_is_zsh() {
  ash_probe=$1
  [ -f "$ash_probe" ] || return 1
  if [ -x "$ash_probe" ]; then
    ash_probe_out=$("$ash_probe" --version 2>/dev/null || true)
    case "$ash_probe_out" in
      *zsh*|*Zsh*|*ZSH*) return 0 ;;
    esac
  fi
  ash_probe_link=$(readlink "$ash_probe" 2>/dev/null || true)
  case "$ash_probe_link" in
    *zsh*|*Zsh*|*ZSH*) return 0 ;;
  esac
  return 1
}

ash_check_target() {
  ash_check_path=$1/$2
  ash_replace_path=''
  [ -e "$ash_check_path" ] || [ -L "$ash_check_path" ] || return 1
  if [ -d "$ash_check_path" ]; then
    note "skipped $ash_check_path: directory left untouched"
    return 0
  fi
  if [ "$ash_check_same" = 1 ] && [ -n "$ash_downloaded_sha" ] && [ -f "$ash_check_path" ]; then
    if [ "$(ash_file_sha "$ash_check_path")" = "$ash_downloaded_sha" ]; then
      ash_same_path=$ash_check_path
      ash_already=1
      return 0
    fi
  fi
  if ash_is_zsh "$ash_check_path"; then
    note "skipped $ash_check_path: existing zsh binary left untouched"
    return 0
  fi
  ash_replace_path=$ash_check_path
  return 1
}

ash_pick_user() {
  ash_pick_dir=$1
  ash_pick_name=$2
  if ash_check_target "$ash_pick_dir" "$ash_pick_name"; then
    return 0
  fi
  if [ ! -d "$ash_pick_dir" ]; then
    if [ "$ASH_DRY_RUN" = 1 ]; then
      ash_parent=$ash_pick_dir
      while [ ! -d "$ash_parent" ] && [ "$ash_parent" != '/' ]; do
        ash_parent=${ash_parent%/*}
      done
      [ -d "$ash_parent" ] && [ -w "$ash_parent" ] || return 1
    else
      mkdir -p "$ash_pick_dir" 2>/dev/null || return 1
    fi
  fi
  if [ -d "$ash_pick_dir" ] && [ ! -w "$ash_pick_dir" ]; then
    return 1
  fi
  ash_target_dir=$ash_pick_dir
  ash_target_name=$ash_pick_name
  ash_target_kind='user bin'
  return 0
}

ash_choose_target() {
  ash_target_dir=''
  ash_target_name=''
  ash_target_kind=''
  ash_already=0
  ash_same_path=''
  ash_replace_path=''
  for ash_sys in $ASH_SYSTEM_BINS; do
    [ -d "$ash_sys" ] && [ -w "$ash_sys" ] || continue
    ash_check_target "$ash_sys" ash || {
      ash_target_dir=$ash_sys
      ash_target_name=ash
      ash_target_kind='writable system bin'
      break
    }
    [ "$ash_already" = 1 ] && break
  done
  if [ "$ash_already" = 0 ] && [ -z "$ash_target_dir" ]; then
    ash_pick_user "$ASH_USER_BIN" ash
  fi
  if [ "$ash_already" = 0 ] && [ -z "$ash_target_dir" ]; then
    ash_pick_user "$HOME/.local/lib/ash/bin" ash
  fi
  if [ "$ash_already" = 1 ]; then
    ash_target_path=$ash_same_path
    ash_target_dir=${ash_same_path%/*}
    ash_target_name=${ash_same_path##*/}
    ash_target_kind='already installed'
    return 0
  fi
  [ -n "$ash_target_dir" ] || die 'every candidate ash path holds a zsh binary; nothing was changed'
  ash_target_path="$ash_target_dir/$ash_target_name"
}

ash_checksum() {
  ash_file=$1
  ash_expected=$2
  ash_actual=$(ash_file_sha "$ash_file")
  ash_expected=$(printf '%s' "$ash_expected" | tr 'A-F' 'a-f')
  ash_actual=$(printf '%s' "$ash_actual" | tr 'A-F' 'a-f')
  case "$ash_expected" in
    *[!0-9a-f]*|'') die "invalid checksum in $ash_sum_url" ;;
  esac
  [ "$ash_actual" = "$ash_expected" ] || die "SHA-256 mismatch for $ash_asset: expected $ash_expected, got $ash_actual"
  note 'SHA-256 checksum verified'
}

# The installed file must be the zsh fork, not busybox ash or another shell.
ash_verify_zsh() {
  ash_bin=$1
  ash_ver=$("$ash_bin" --version 2>/dev/null || true)
  case "$ash_ver" in
    *zsh*|*Zsh*|*ZSH*) note "verified zsh binary: $ash_ver" ;;
    *) die "binary does not report a zsh version ('$ash_ver'); refusing to install" ;;
  esac
  ash_array_test=$("$ash_bin" -f -c 'a=(one two); print -r -- ${a[2]}' 2>/dev/null || true)
  [ "$ash_array_test" = 'two' ] || die "binary failed the zsh array/print syntax test (got '$ash_array_test'); refusing to install"
  note 'verified basic zsh syntax: arrays and print -r'
}

ash_install_binary() {
  ash_source_file=$1
  if ash_is_zsh "$ash_target_path"; then
    die "$ash_target_path now holds a zsh binary; left it untouched"
  fi
  if [ -n "$ash_replace_path" ] && [ "$ash_replace_path" = "$ash_target_path" ]; then
    note "replacing non-zsh $ash_target_path"
  fi
  ash_stage="$ash_target_dir/.ash-install.$$"
  cp "$ash_source_file" "$ash_stage" || die "cannot write to $ash_target_dir"
  chmod 755 "$ash_stage"
  mv -f "$ash_stage" "$ash_target_path"
  ash_stage=''
}

ash_build_source() {
  ash_cc=''
  for ash_candidate in cc gcc clang; do
    if command -v "$ash_candidate" >/dev/null 2>&1; then
      ash_cc=$ash_candidate
      break
    fi
  done
  [ -n "$ash_cc" ] || die 'source build needs a C compiler (cc, gcc or clang)'
  command -v make >/dev/null 2>&1 || die 'source build needs make'
  command -v tar >/dev/null 2>&1 || die 'source build needs tar'

  # Compile a tiny probe: the fork needs libcurl, sqlite3 and OpenSSL headers.
  ash_tmp=$(mktemp -d "${TMPDIR:-/tmp}/ash-build-check.XXXXXX") || die 'could not create a temporary directory'
  printf '%s\n' '#include <curl/curl.h>' '#include <sqlite3.h>' '#include <openssl/ssl.h>' 'int main(void) { return 0; }' \
    | "$ash_cc" -x c - -o "$ash_tmp/probe" >"$ash_tmp/probe.log" 2>&1 \
    || die "source build needs libcurl, sqlite3 and OpenSSL development headers (probe with $ash_cc failed; see $ash_tmp/probe.log)"

  if [ "$ASH_DRY_RUN" = 1 ]; then
    note "dry run: no prebuilt $ash_asset in release $ASH_TAG"
    note "dry run: prerequisites found ($ash_cc, make, tar, curl/sqlite3/openssl headers)"
    note "dry run: would try $ASH_SOURCE_BASE/tags/$ASH_TAG.tar.gz, then $ASH_SOURCE_BASE/heads/$ASH_SOURCE_FALLBACK.tar.gz"
    note "dry run: would run ./configure && make, then install $ash_target_path"
    exit 0
  fi

  note "no prebuilt $ash_asset in release $ASH_TAG; building from source"
  ash_fetch_source() {
    ash_fetch_url=$1
    ash_fetch_name=$2
    curl -fsSL "$ash_fetch_url" -o "$ash_tmp/$ash_fetch_name.tar.gz" || return 1
    mkdir -p "$ash_tmp/$ash_fetch_name" || return 1
    tar -xzf "$ash_tmp/$ash_fetch_name.tar.gz" -C "$ash_tmp/$ash_fetch_name" || return 1
    ash_src=$(find "$ash_tmp/$ash_fetch_name" -mindepth 1 -maxdepth 1 -type d | sed -n '1p')
    [ -n "$ash_src" ] && [ -f "$ash_src/configure" ] && [ -f "$ash_src/Src/zsh.mdd" ]
  }

  if ash_fetch_source "$ASH_SOURCE_BASE/tags/$ASH_TAG.tar.gz" tag; then
    note "using source from release tag $ASH_TAG"
  elif ash_fetch_source "$ASH_SOURCE_BASE/heads/$ASH_SOURCE_FALLBACK.tar.gz" fallback; then
    note "release tag $ASH_TAG has no buildable zsh fork source; using $ASH_SOURCE_FALLBACK instead"
  else
    die "no buildable zsh source at $ASH_SOURCE_BASE/tags/$ASH_TAG.tar.gz or $ASH_SOURCE_BASE/heads/$ASH_SOURCE_FALLBACK.tar.gz"
  fi
  note "building from source in $ash_src"
  (cd "$ash_src" && ./configure && make) || die "source build failed (tree kept at $ash_src)"
  [ -x "$ash_src/Src/zsh" ] || die "build finished without $ash_src/Src/zsh"
  ash_built_file=$ash_src/Src/zsh
}

# Dry run: choose a target and print the plan without changing the filesystem.
if [ "$ASH_DRY_RUN" = 1 ]; then
  ash_choose_target
  note "dry run: target $ash_target_path ($ash_target_kind)"
fi

# Use the real latest release tag unless the caller supplied a verified one.
if [ -z "$ASH_TAG" ]; then
  ASH_TAG=$(curl -fsSL "$ASH_API" 2>/dev/null | sed -n 's/.*"tag_name"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' | sed -n '1p')
  [ -n "$ASH_TAG" ] || die "could not determine the latest release tag from $ASH_API (set ASH_INSTALL_TAG to override)"
fi

ash_asset="ash-$ash_os-$ash_arch"
ash_url="$ASH_DOWNLOAD_BASE/$ASH_TAG/$ash_asset"
ash_sum_url="$ash_url.sha256"

ash_tmp=''
ash_stage=''
cleanup() {
  [ -z "$ash_stage" ] || rm -f "$ash_stage"
  [ -z "$ash_tmp" ] || rm -rf "$ash_tmp"
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM

ash_has_asset() {
  curl -fsSI "$1" >/dev/null 2>&1
}

ash_built_file=''
if [ "$ASH_FORCE_SOURCE" != 1 ] && ash_has_asset "$ash_url"; then
  if [ "$ASH_DRY_RUN" = 1 ]; then
    note "dry run: would download $ash_url"
    note "dry run: would verify $ash_sum_url when published"
    note "dry run: would install $ash_target_path"
    exit 0
  fi
  ash_tmp=$(mktemp -d "${TMPDIR:-/tmp}/ash-install.XXXXXX") || die 'could not create a temporary directory'
  curl -fsSL "$ash_url" -o "$ash_tmp/ash" || die "could not download $ash_url"
  [ -s "$ash_tmp/ash" ] || die "downloaded $ash_asset is empty"
  if ash_has_asset "$ash_sum_url"; then
    curl -fsSL "$ash_sum_url" -o "$ash_tmp/ash.sha256" || die "could not download $ash_sum_url"
    ash_expected=$(awk 'NF { print $1; exit }' "$ash_tmp/ash.sha256")
    ash_checksum "$ash_tmp/ash" "$ash_expected"
  else
    note "warning: $ash_asset.sha256 is not published; checksum verification skipped"
  fi
  chmod 755 "$ash_tmp/ash"
  ash_built_file=$ash_tmp/ash
else
  ash_build_source
fi

ash_verify_zsh "$ash_built_file"
ash_downloaded_sha=$(ash_file_sha "$ash_built_file")
ash_check_same=1
ash_choose_target
if [ "$ash_already" = 1 ]; then
  note "ash is already installed at $ash_target_path with the same binary; nothing changed"
  exit 0
fi

ash_install_binary "$ash_built_file"
note "ash installed at $ash_target_path ($ash_target_kind)"
case ":$PATH:" in
  *":$ash_target_dir:"*) ;;
  *) note "$ash_target_dir is not on your PATH. Add this to your shell config and reopen the shell:"
     note "  export PATH=\"$ash_target_dir:\$PATH\"" ;;
esac
