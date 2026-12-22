"""Optional macOS interface selection for the cloud classroom CLI."""

import re
import select
import socket
import subprocess
import sys
import threading
from contextlib import contextmanager
from contextvars import ContextVar
from http.server import BaseHTTPRequestHandler
from socketserver import ThreadingTCPServer
from unittest.mock import patch

media_proxy = ContextVar("media_proxy", default=None)
CAMPUS_HOST = re.compile(r"(?:[a-z0-9-]+\.)*seu\.edu\.cn:443", re.IGNORECASE | re.ASCII)


def interface_config(name):
    if sys.platform != "darwin":
        raise ValueError("--campus-interface 仅支持 macOS，其他系统请使用默认校园网连接")
    if not re.fullmatch(r"en[0-9]+", name):
        raise ValueError("请指定连接校园网的物理网卡，例如 en0")
    try:
        index = socket.if_nametoindex(name)
        result = subprocess.check_output(
            ["/usr/sbin/ipconfig", "getoption", name, "domain_name_server"],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=5,
        )
        dns_ip = result.split()[0]
        socket.inet_pton(socket.AF_INET, dns_ip)
        return index, dns_ip
    except (OSError, subprocess.SubprocessError, IndexError) as error:
        raise ValueError("该网卡没有可用的校园 DNS，请核对网卡和校园网连接") from error


def bound(index, kind):
    sock = socket.socket(socket.AF_INET, kind)
    try:
        sock.settimeout(15)
        # IP_BOUND_IF on Darwin, scoped to this socket only.
        sock.setsockopt(socket.IPPROTO_IP, getattr(socket, "IP_BOUND_IF", 25), index)
        return sock
    except OSError:
        sock.close()
        raise


def resolve(host, index, dns_ip):
    import dns.exception
    import dns.message
    import dns.query

    request = dns.message.make_query(host + ".", "A")
    try:
        with bound(index, socket.SOCK_DGRAM) as sock:
            sock.setblocking(False)
            reply = dns.query.udp(request, dns_ip, timeout=5, sock=sock)
        answer = reply.resolve_chaining().answer
        if not answer:
            raise OSError("校园 DNS 未返回地址")
        return answer[0].address
    except dns.exception.DNSException as error:
        raise OSError("校园 DNS 查询失败") from error


class CampusConnection(BaseHTTPRequestHandler):
    """Relay TLS unchanged. Only SEU HTTPS destinations are accepted."""

    timeout = 15
    rbufsize = 0

    def log_message(self, *args):
        pass

    def do_CONNECT(self):  # noqa: N802 - HTTP handler convention
        if not CAMPUS_HOST.fullmatch(self.path):
            self.send_error(403)
            return
        index, dns_ip = self.server.interface
        connected = False
        try:
            ip = resolve(self.path.split(":")[0], index, dns_ip)
            with bound(index, socket.SOCK_STREAM) as upstream:
                upstream.connect((ip, 443))
                self.send_response_only(200, "Connection established")
                self.end_headers()
                connected = True
                peers = [self.connection, upstream]
                while True:
                    active = select.select(peers, [], [], 120)[0]
                    if not active:
                        return
                    for src in active:
                        data = src.recv(65536)
                        if not data:
                            return
                        peers[1 - peers.index(src)].sendall(data)
        except OSError:
            if not connected:
                self.send_error(502)


@contextmanager
def campus_network(interface=None):
    """Share one scoped route across SEUdaily's login, course API and media requests."""
    if not interface:
        yield
        return
    from seudaily import browser_runtime, campus_auth

    config = interface_config(interface)
    with ThreadingTCPServer(("127.0.0.1", 0), CampusConnection) as server:
        server.daemon_threads = True
        server.interface = config
        address = f"http://127.0.0.1:{server.server_address[1]}"
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        token = media_proxy.set(address)
        try:
            # SEUdaily imports the same proxy hook separately in its two clients.
            with (
                patch.object(campus_auth, "campus_proxy", return_value=address),
                patch.object(browser_runtime, "campus_proxy", return_value=address),
            ):
                yield config
        finally:
            media_proxy.reset(token)
            server.shutdown()
            thread.join()
