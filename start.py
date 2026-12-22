"""Launch a cloud classroom lookup, a single lesson or an entire semester."""

import hashlib
import os
import shutil
import subprocess
import sys
import venv
from pathlib import Path


def check_python(python):
    test = "import sys;sys.exit(sys.version_info[:2] not in [(3,11),(3,12)] or sys.maxsize < 2**32)"
    try:
        result = subprocess.run([str(python), "-c", test], capture_output=True, timeout=10)
        return result.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def main():
    os.chdir(Path(__file__).resolve().parent)
    if os.name == "nt":
        os.environ.update(PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
        if sys.version_info[:2] not in ((3, 11), (3, 12)) or sys.maxsize < 2**32:
            sys.exit("请双击 start.cmd 自动选择 64 位 Python 3.12 或 3.11。")
    elif sys.version_info < (3, 11):
        sys.exit("请使用 Python 3.11 或 3.12。")
    if any(x in sys.argv[1:] for x in ("-h", "--help")):
        return subprocess.run([sys.executable, "scripts/sample.py", "--help"], check=True)
    env = Path(".sample-venv")
    bindir = env / ("Scripts" if os.name == "nt" else "bin")
    python = bindir / ("python.exe" if os.name == "nt" else "python")
    marker = env / "ready"
    if not python.exists():
        marker.unlink(missing_ok=True)
        venv.create(env, with_pip=True)
    if os.name == "nt" and not check_python(python):
        sys.exit("虚拟环境已失效。请关闭相关程序，将 .sample-venv 改名后重新启动。")

    def run(*args):
        subprocess.run([str(python), *args], check=True)

    digest = hashlib.sha256(
        b"".join(Path(p).read_bytes() for p in ("requirements.txt", "requirements-local.txt"))
    ).hexdigest()
    if not marker.exists() or marker.read_text("utf-8").strip() != digest:
        if not shutil.which("git"):
            sys.exit("请安装 Git 并重新启动。Windows 可运行 winget install -e --id Git.Git")
        print("正在安装本地依赖和浏览器。首次运行需联网。", flush=True)
        run("-m", "pip", "install", "-r", "requirements.txt")
        run("-m", "pip", "check")
        marker.write_text(digest, "utf-8")
    browser_check = (
        "from pathlib import Path; from playwright.sync_api import sync_playwright; "
        "p=sync_playwright().start(); ok=Path(p.chromium.executable_path).is_file(); "
        "p.stop(); raise SystemExit(0 if ok else 1)"
    )
    if subprocess.run([str(python), "-c", browser_check], capture_output=True).returncode:
        try:
            run("-m", "playwright", "install", "chromium")
        except subprocess.CalledProcessError:
            if os.name != "nt":
                raise
            print("Chromium 下载失败，本次尝试使用系统 Edge。下次启动会重试安装。")
            os.environ["SEUDAILY_BROWSER"] = "msedge"

    os.environ.setdefault("SEUDAILY_BROWSER", "chromium")
    run("scripts/sample.py", *sys.argv[1:])


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as e:
        sys.exit(e.returncode or 1)
    except OSError as e:
        sys.exit("启动失败，请检查目录可写、空间充足且路径较短。错误号 " + str(e.errno))
