#!/bin/sh
# Install the public launcher from a trusted main checkout. Homebrew verifies its archive.
set -eu
root=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd -P)
tap=modulexai/modulex
formula=$tap/modulex
source_file=$root/Formula/modulex.rb

fail() {
    printf '%s\n' "$1" >&2
    exit 1
}

for cmd in brew git; do
    command -v "$cmd" >/dev/null || fail "Install $cmd before continuing."
done
test -f "$source_file" || fail "Use a main checkout that contains the release formula."
if ! brew tap | grep -Fxq "$tap"; then
    brew tap "$tap" https://github.com/ModuleXAI/modulex.git
fi
checkout=$(brew --repository "$tap")
case "$(git -C "$checkout" remote get-url origin)" in
    https://github.com/ModuleXAI/modulex.git|git@github.com:ModuleXAI/modulex.git) ;;
    *) fail "Unexpected tap origin. Verify the existing ModuleX tap." ;;
esac
cmp -s "$source_file" "$checkout/Formula/modulex.rb" || fail "Update the tap and checkout to the same version."
if brew help trust >/dev/null 2>&1; then
    brew trust --formula "$formula"
fi
if brew list --formula --versions "$formula" >/dev/null 2>&1; then
    brew upgrade "$formula"
else
    brew install "$formula"
fi
"$(brew --prefix "$formula")/bin/modulex" --version
