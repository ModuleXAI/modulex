#!/bin/sh
# Install a private launcher from a trusted main checkout without storing a GitHub token.
set -eu
root=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd -P)
version=$(cat "$root/VERSION")
tap=modulexai/modulex
formula=$tap/modulex
source_file=$root/Formula/modulex.rb
name=modulex-$version-cli.tar.gz

fail() {
    printf '%s\n' "$1" >&2
    exit 1
}

for cmd in brew gh git; do
    command -v "$cmd" >/dev/null || fail "Install $cmd before continuing."
done
test -f "$source_file" || fail "Use a main checkout that contains the release formula."
gh api repos/ModuleXAI/modulex --jq .id | grep -qx '1494938363' || fail "Check GitHub CLI repository access."
if ! brew tap | grep -Fxq "$tap"; then
    brew tap "$tap" https://github.com/ModuleXAI/modulex.git
fi
checkout=$(brew --repository "$tap")
case "$(git -C "$checkout" remote get-url origin)" in
    https://github.com/ModuleXAI/modulex.git|git@github.com:ModuleXAI/modulex.git) ;;
    *) fail "Unexpected tap origin. Verify the existing ModuleX tap." ;;
esac
cmp -s "$source_file" "$checkout/Formula/modulex.rb" || fail "Update the tap and checkout to the same version."
# The cache query loads the formula before 'brew install' can trust its fully qualified name.
if brew help trust >/dev/null 2>&1; then
    brew trust --formula "$formula"
fi
cache=$(brew --cache --build-from-source "$formula")
case "$cache" in
    "$(brew --cache)"/downloads/*--"$name") ;;
    *) fail "Unexpected Homebrew cache path." ;;
esac
mkdir -p "$(dirname "$cache")"
if ! test -f "$cache"; then
    work=$(mktemp -d "$(dirname "$cache")/modulex.XXXXXXXX")
    cleanup() {
        if test -f "$work/$name"; then
            unlink "$work/$name"
        fi
        rmdir "$work"
    }
    trap cleanup EXIT
    gh release download "v$version" --repo ModuleXAI/modulex -p "$name" -D "$work"
    ln "$work/$name" "$cache"
fi
# Homebrew verifies the cached file against the formula before extracting it.
if brew list --formula --versions "$formula" >/dev/null 2>&1; then
    brew upgrade "$formula"
else
    brew install "$formula"
fi
"$(brew --prefix "$formula")/bin/modulex" --version
