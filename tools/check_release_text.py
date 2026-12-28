"""Refuse release inputs that still contain an unresolved named placeholder."""
import re
import subprocess
import sys
from pathlib import Path

PLACEHOLDER = re.compile(r"@[A-Z][A-Z0-9_]*@")
ROOT = Path(__file__).resolve().parents[1]


def check_text(paths, root):
    problems = []
    for path in paths:
        if not path.is_file():
            continue
        try:
            content = path.read_text(encoding="utf-8")
        except UnicodeError:
            continue
        for line, text in enumerate(content.splitlines(), 1):
            for match in PLACEHOLDER.findall(text):
                problems.append(f"{path.relative_to(root)}:{line}: unresolved {match}")
    return problems


def main():
    # Include new release files too. Ignored build outputs and submodules are not
    # release text. Their changes are reproduced from these inputs by apply.py.
    listed = subprocess.check_output(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"], cwd=ROOT
    ).decode().split("\0")
    problems = check_text((ROOT / name for name in sorted(set(listed)) if name), ROOT)
    if problems:
        print("Release text is incomplete.")
        print("\n".join(problems))
        return 1
    print("Release text has no unresolved placeholders.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
