"""Offline installation. No network, subprocess, credentials or modifications to existing files."""

from pathlib import Path
import sys
from zipfile import ZipFile


def install():
    if sys.argv[1:] in (["--help"], ["-h"]):
        print("python agent-workbench.pyz <空目录>\n离线安装到新目录，不覆盖现有文件。")
        return
    if len(sys.argv) != 2 or sys.argv[1].startswith("-"):
        raise SystemExit("python agent-workbench.pyz <空目录>")
    target = Path(sys.argv[1]).resolve()
    target.mkdir(parents=True, exist_ok=True)
    if any(target.iterdir()):
        raise SystemExit("请使用空目录，现有文件未修改。")
    with ZipFile(sys.argv[0]) as package:
        for name in package.namelist():
            if not name.startswith("app/"):
                continue
            path = (target / name[4:]).resolve()
            if target not in path.parents:
                raise SystemExit("无效安装路径")
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as file:
                file.write(package.read(name))
    print("安装完成。请阅读 docs/quickstart.md，使用部署方提供的配置启动。")


if __name__ == "__main__":
    install()
