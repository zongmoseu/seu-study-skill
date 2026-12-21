"""One-session launcher for a computer with approved access to the university network."""

import hashlib
import os
import subprocess
import sys
import venv
from pathlib import Path


def main():
    os.chdir(Path(__file__).resolve().parent)
    if sys.version_info < (3, 11):
        sys.exit("请使用 Python 3.11 或 3.12。")
    if any(x in sys.argv[1:] for x in ("-h", "--help")):
        return subprocess.run([sys.executable, "scripts/sample.py", "--help"], check=True)
    env = Path(".sample-venv")
    bindir = env / ("Scripts" if os.name == "nt" else "bin")
    python = bindir / ("python.exe" if os.name == "nt" else "python")
    if not python.exists():
        venv.create(env, with_pip=True)

    def run(*args):
        subprocess.run([str(python), *args], check=True)

    marker = env / "ready"
    digest = hashlib.sha256(
        b"".join(Path(p).read_bytes() for p in ("requirements.txt", "requirements-local.txt"))
    ).hexdigest()
    if not marker.exists() or marker.read_text().strip() != digest:
        print("正在安装本地依赖和浏览器。首次运行需联网。", flush=True)
        run("-m", "pip", "install", "-r", "requirements.txt")
        run("-m", "playwright", "install", "chromium")
        marker.write_text(digest)
    os.environ["SEUDAILY_BROWSER"] = "chromium"
    run("scripts/sample.py", *sys.argv[1:])


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as e:
        sys.exit(e.returncode or 1)
