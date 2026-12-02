"""Fail on common credential patterns; never print matched secret contents.

Not a guarantee against every secret type. Run alongside GitHub secret scanning.
"""

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PATTERNS = [
    re.compile(rb"github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(rb"gh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(rb"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    re.compile(rb"AKIA[A-Z0-9]{16}"),
]
EXCLUDED = {
    ".git",
    "build",
    "dist",
    "node_modules",
    "__pycache__",
    ".flatpak-builder",
    "flatpak-build",
    "flatpak-repo",
    ".mypy_cache",
    ".ruff_cache",
    "artifacts",
}


def unsafe(data):
    return any(pattern.search(data) for pattern in PATTERNS)


def main():
    problems = []
    for path in ROOT.rglob("*"):
        if any(part in EXCLUDED for part in path.relative_to(ROOT).parts):
            continue
        if path.is_file() and path.suffix not in {".png", ".gz", ".zip", ".flatpak", ".whl"}:
            if unsafe(path.read_bytes()):
                problems.append(str(path.relative_to(ROOT)))
    if (ROOT / ".git").exists():
        revisions = subprocess.check_output(
            ["git", "rev-list", "--all"], cwd=ROOT, text=True
        ).splitlines()
        for revision in revisions:
            data = subprocess.check_output(
                ["git", "show", "--format=fuller", revision, "--"], cwd=ROOT
            )
            if unsafe(data):
                problems.append("history commit " + revision[:12])
    if problems:
        raise SystemExit("Possible credentials detected (values redacted): " + ", ".join(problems))
    print("Common credential patterns: none found in project or available commit diffs.")


if __name__ == "__main__":
    main()
