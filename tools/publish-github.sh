#!/bin/sh
# Run on your own computer after: gh auth login --web --scopes workflow
# No PAT arguments, files, environment variables, or token output are required.
set -eu
[ "$#" -eq 1 ] || { echo 'Usage: sh tools/publish-github.sh OWNER/PLPower' >&2; exit 2; }
case "$1" in
    *[!A-Za-z0-9_./-]*|/*|*/|*/*/*|*..*) echo 'Invalid OWNER/REPO.' >&2; exit 2 ;;
    */*) ;;
    *) echo 'Use OWNER/REPO.' >&2; exit 2 ;;
esac
ROOT=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
cd "$ROOT"
gh auth status >/dev/null 2>&1 || { echo 'First run: gh auth login --web --scopes workflow' >&2; exit 1; }
git var GIT_AUTHOR_IDENT >/dev/null
python3 tools/scan_secrets.py
echo 'This will create a PUBLIC repository and publish its source commits. Credentials must never be committed.'
if [ ! -d .git ]; then
    git init -b main
fi
git add .
if ! git diff --cached --quiet; then
    git commit -m 'Build PLPower Flatpak with sandbox tests and optional host integration'
fi
python3 tools/scan_secrets.py
gh repo create "$1" --public --source=. --remote=origin --push
echo 'Repository created. Review the Actions tab; workflows have not been pre-certified on remote runners.'
