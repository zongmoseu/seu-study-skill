"""Read-only checks for the classroom. Never log URLs, proxy settings or cookies."""

import os
import socket
import ssl
import subprocess
import sys
import time
from pathlib import Path

import httpx

VPN = "https://vpn.seu.edu.cn"
PORTAL = "cvs.seu.edu.cn"
TRANSIENT = (httpx.NetworkError, httpx.TimeoutException, httpx.RemoteProtocolError)


class MediaDenied(ValueError):
    """An authenticated playback URL has expired or is forbidden."""


def cause(error, cls):
    while error is not None:
        if isinstance(error, cls):
            return True
        error = error.__cause__
    return False


def tls_problem(error):
    # A tunnel that is not up yet can close TLS early without presenting a certificate.
    if cause(error, ssl.SSLCertVerificationError) or "CERTIFICATE_VERIFY_FAILED" in str(error):
        return "TLS 证书校验失败"
    if cause(error, ssl.SSLEOFError) or "UNEXPECTED_EOF_WHILE_READING" in str(error):
        return "TLS 连接提前中断"
    if cause(error, ssl.SSLError):
        return "TLS 连接失败"
    return None


def retry_read(action, *args):
    """Only for idempotent reads. Never repeat a browser login or a permission denial."""
    for attempt in range(3):
        try:
            return action(*args)
        except TRANSIENT as error:
            if attempt == 2 or tls_problem(error) == "TLS 证书校验失败":
                raise
            print("连接暂时中断，正在重试读取…", flush=True)
            time.sleep(2**attempt)


def windows_route():
    if sys.platform != "win32":
        return "unknown"
    # Restrict output to a category. A running service alone cannot prove connectivity.
    script = """
    $ErrorActionPreference = 'Stop'
    $service = Get-Service aTrustService -ErrorAction SilentlyContinue
    if (!$service) { 'absent'; exit }
    if ($service.Status -ne 'Running') { 'stopped'; exit }
    $ip = [System.Net.Dns]::GetHostAddresses('cvs.seu.edu.cn') |
        Where-Object AddressFamily -eq InterNetwork | Select-Object -First 1
    if ($ip) {
        $route = Find-NetRoute -RemoteIPAddress $ip.IPAddressToString | Select-Object -First 1
        $adapter = Get-NetAdapter -InterfaceIndex $route.InterfaceIndex
        if ($adapter.InterfaceDescription -match 'aTrust') { 'tunnel'; exit }
    }
    'running'
    """
    exe = (
        Path(os.environ.get("SystemRoot", r"C:\Windows"))
        / "System32/WindowsPowerShell/v1.0/powershell.exe"
    )
    try:
        result = subprocess.run(
            [str(exe), "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True,
            timeout=12,
            check=True,
        )
        return result.stdout.decode("ascii", "ignore").strip()
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def guidance(route, ok):
    if ok:
        if route == "tunnel":
            return "云课堂可达，检测到 aTrust 路由。课程权限仍需登录确认。"
        return "云课堂可达，可继续使用当前网络。无需另启 VPN。"
    if route == "tunnel":
        return "已检测到 aTrust 路由，请核对客户端在线状态、学校服务和代理后重试。"
    if route == "absent":
        return f"校内请核对校园网。校外未检测到 aTrust 服务，请从 {VPN} 获取官方客户端并登录。"
    return f"校内请核对校园网。校外请在官方 aTrust 客户端连接 {VPN} 并由本人认证后重试。"


def error_hint(error):
    name = type(error).__name__
    problem = tls_problem(error)
    if problem == "TLS 证书校验失败":
        return "TLS 证书校验失败，请检查系统时间、证书链和代理，保持证书校验开启。"
    if problem:
        return problem + "，请检查代理及校园网络。 " + guidance(windows_route(), False)
    if name == "MediaDenied":
        return "媒体访问被拒绝或链接失效，请重新查询回放并核对授权。"
    if name == "CampusAuthError":
        return "校园认证已失效或未完成，请重新启动并在学校网页登录（fetch 加 --login）。"
    if name == "CourseAPIError":
        if getattr(error, "forbidden", False):
            return "学校未授权访问此资源，请核对账号权限。"
        return "课程接口未返回可用数据，请检查平台状态、学期和账号权限。"
    if name in ("TimeoutError", "TargetClosedError"):
        return "浏览器操作超时或窗口关闭，请确认网络并重新启动，在学校页面完成认证。"
    if isinstance(error, httpx.TransportError):
        if sys.platform == "darwin":
            return "云课堂连接失败。请检查校园网，多网卡时可指定 --campus-interface en0。"
        return (
            guidance(windows_route(), False)
            + " 可运行 --doctor 分别检查 DNS、代理、浏览器和 HTTPS。"
        )
    return None


def http_check(url, trust_env, *, proxy=None):
    try:
        with httpx.Client(
            trust_env=trust_env, proxy=proxy, timeout=8, follow_redirects=False
        ) as client:
            response = client.get(url)
            if response.status_code == 200 and 'id="app"' in response.text:
                return "通过"
            return f"非预期响应 HTTP {response.status_code}"
    except (httpx.HTTPError, ValueError, OSError, ImportError) as error:
        return tls_problem(error) or type(error).__name__


def browser_check(url, *, proxy=None):
    from playwright.sync_api import Error, sync_playwright
    from seudaily.browser_runtime import launch_browser

    try:
        with sync_playwright() as pw:
            browser = launch_browser(pw, visible=False)
            try:
                options = {"proxy": {"server": proxy}} if proxy else {}
                page = browser.new_page(**options)
                response = page.goto(url, wait_until="domcontentloaded", timeout=15000)
                if (
                    response
                    and response.ok
                    and page.url.startswith(url)
                    and page.locator("#app").count()
                ):
                    return "通过"
                return "未到达云课堂"
            finally:
                browser.close()
    except Error as error:
        if "ERR_CERT" in str(error):
            return "浏览器证书失败"
        if "ERR_" in str(error):
            return "浏览器网络访问失败"
        return "启动或访问失败"


def diagnose(config=None):
    from seudaily.campus_endpoints import UI_URL

    if config is not None:
        from campus_network import media_proxy, resolve

        proxy = media_proxy.get()
        if not proxy:
            raise ValueError("指定网卡的连接未建立")
        try:
            resolve(PORTAL, *config)
        except OSError:
            print("指定网卡 DNS 解析失败，请核对网卡和校园网连接")
            raise SystemExit(1) from None
        print("指定网卡 DNS 正常")
        direct = http_check(UI_URL, False, proxy=proxy)
        browser = browser_check(UI_URL, proxy=proxy)
        print("指定网卡 Python", direct, "｜浏览器", browser)
        if direct != "通过" or browser != "通过":
            raise SystemExit(1)
        return

    route = windows_route()
    if sys.platform == "win32":
        print(
            "aTrust",
            {
                "tunnel": "目标路由匹配",
                "running": "服务运行，目标路由未匹配",
                "absent": "未检测到服务",
                "stopped": "服务未运行",
            }.get(route, "状态未知"),
        )
    try:
        socket.getaddrinfo(PORTAL, 443, type=socket.SOCK_STREAM)
        print("系统 DNS 已返回地址")
    except OSError:
        print("系统 DNS 解析失败")
    direct = http_check(UI_URL, False)
    default = http_check(UI_URL, True)
    browser = browser_check(UI_URL)
    print("Python 校园直连", direct, "｜默认代理设置", default, "｜浏览器", browser)
    if direct != default:
        print("两种 HTTP 路径结果不同，请核对代理。程序对学校媒体沿用校园接口的网络设置。")
    if browser == "通过" and direct != "通过":
        print("仅浏览器可达时，请检查系统与 Python 信任的证书、DNS 和 aTrust 路由。")
    if direct == "通过" and browser != "通过":
        print("Python 访问正常，请检查浏览器安装、代理和学校页面能否打开。")
    else:
        print(guidance(route, direct == "通过"))
    if direct != "通过" or browser != "通过":
        raise SystemExit(1)
