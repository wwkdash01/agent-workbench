"""Build a self-extracting starter using only an explicit committed release tree."""

import hashlib
from pathlib import Path
import subprocess
import sys
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


def build(destination):
    root = Path(__file__).resolve().parents[1]

    def git(*args):
        return subprocess.check_output(["git", *args], cwd=root)

    sha = git("rev-parse", "HEAD").decode().strip()
    files = git("ls-tree", "--name-only", "-r", sha).decode().splitlines()
    allowed = {
        "Dockerfile",
        ".dockerignore",
        ".gitignore",
        "README.md",
        "backend/requirements.txt",
        "compose.yaml",
        ".env.example",
        "README.en.md",
        "CONTRIBUTING.md",
        "CHANGELOG.md",
        "SECURITY.md",
        "frontend/tsconfig.json",
        "examples/review/README.md",
        "frontend/index.html",
        "frontend/package.json",
        "frontend/package-lock.json",
        "frontend/vite.config.js",
        "scripts/export.py",
        "deploy.example.json",
    }
    prefixes = ("backend/workbench/", "backend/agent_workbench/", "frontend/src/", "frontend/ui/", "docs/")
    suffixes = (".py", ".md", ".jsx", ".js", ".tsx", ".ts", ".css", ".png", ".svg")
    missing = allowed.difference(files)
    if missing:
        raise SystemExit("Commit all starter files before packaging.")
    with ZipFile(destination, "x") as archive:

        def add(name, data):
            archive.writestr(ZipInfo(name), data, compress_type=ZIP_DEFLATED)

        add("__main__.py", git("show", sha + ":scripts/install.py"))
        add("app/RELEASE", (sha + "\n").encode())
        for name in files:
            if name in allowed or (name.startswith(prefixes) and name.endswith(suffixes)):
                add("app/" + name, git("show", sha + ":" + name))
    print(sha, hashlib.sha256(destination.read_bytes()).hexdigest())


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("python scripts/package.py <new-file.pyz>")
    build(Path(sys.argv[1]))
