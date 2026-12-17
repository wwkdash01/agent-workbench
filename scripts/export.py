"""Export or verify a release in an existing host. Host adapters remain untouched."""
import argparse
import hashlib
from pathlib import Path
import shutil

root = Path(__file__).resolve().parents[1]
cli = argparse.ArgumentParser()
cli.add_argument("--python", required=True, type=Path)
cli.add_argument("--ui", required=True, type=Path)
cli.add_argument("--check", action="store_true")
args = cli.parse_args()
digest = hashlib.sha256()
count = 0
for source, destination, suffixes in (
    ("backend/agent_workbench", args.python, (".py",)),
    ("frontend/ui", args.ui, (".css", ".ts", ".tsx")),
):
    for src in sorted((root / source).rglob("*")):
        if src.suffix not in suffixes or src.name == "__init__.py":
            continue
        dest = destination / src.relative_to(root / source)
        if not args.check:
            dest.parent.mkdir(parents=True, exist_ok=True)
            if src.resolve() != dest.resolve():
                shutil.copyfile(src, dest)
        if not dest.is_file() or src.read_bytes() != dest.read_bytes():
            raise SystemExit(f"Host differs at {src.relative_to(root)}")
        digest.update(src.relative_to(root).as_posix().encode() + b"\0")
        digest.update(hashlib.sha256(dest.read_bytes()).digest())
        count += 1
print(count, digest.hexdigest())
