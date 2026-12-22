"""No school login, live network, administrator privileges or real student data."""

import contextlib
import io
import os
import shutil
import ssl
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import httpx

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / "scripts"))
import campus
import connection
import media
import sample
import stream_audio
from seudaily.campus_auth import CampusAuthError
from seudaily.course_http import CourseAPIError, CourseHTTPClient
from test_study import LESSON, FakeCampus


class Network(unittest.TestCase):
    def test_doctor_off_campus(self):
        with (
            patch.object(connection, "windows_route", return_value="absent"),
            patch.object(connection, "browser_check", return_value="通过"),
            patch.object(connection.socket, "getaddrinfo", side_effect=OSError("private")),
            patch.object(connection, "http_check", side_effect=["连接失败", "通过"]),
            patch.object(campus, "service") as service,
            patch.object(sys, "argv", ["sample.py", "--doctor"]),
            contextlib.redirect_stdout(io.StringIO()) as out,
            self.assertRaises(SystemExit) as exit_code,
        ):
            sample.sample()
        self.assertEqual(exit_code.exception.code, 1)
        self.assertIn(connection.VPN, out.getvalue())
        self.assertIn("DNS", out.getvalue())
        self.assertIn("代理", out.getvalue())
        self.assertNotIn("private", out.getvalue())
        service.assert_not_called()

    def test_direct_and_vpn(self):
        for route in ("absent", "running", "stopped", "unknown"):
            self.assertNotIn(connection.VPN, connection.guidance(route, True))
            self.assertIn(connection.VPN, connection.guidance(route, False))
        self.assertIn("路由", connection.guidance("tunnel", True))
        self.assertNotIn("可达", connection.guidance("tunnel", False))

    def test_route_probe_failure_is_not_disconnect(self):
        with patch.object(sys, "platform", "win32"), patch("subprocess.run", side_effect=OSError):
            self.assertEqual(connection.windows_route(), "unknown")

    def test_expired_session_is_refreshed_once(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            CourseHTTPClient(Path(folder) / "cookies.json") as client,
        ):
            client.token = "expired"
            with (
                patch.object(client, "authenticate") as renew,
                patch.object(
                    client.session.client,
                    "get",
                    side_effect=[
                        httpx.Response(401, json={}),
                        httpx.Response(200, json={"status": 200}),
                    ],
                ),
            ):
                self.assertEqual(connection.retry_read(client.get, "/mock"), {"status": 200})
                renew.assert_called_once()

    def test_auth_and_permissions_are_not_retried(self):
        for exc in (
            CampusAuthError("auth_required", "private"),
            CourseAPIError("private", forbidden=True),
        ):
            read = Mock(side_effect=exc)
            with self.assertRaises(type(exc)):
                connection.retry_read(read)
            read.assert_called_once()
            self.assertNotIn("private", connection.error_hint(exc))

    def test_tunnel_tls_eof_is_not_a_certificate_error(self):
        err = httpx.ConnectError("private")
        err.__cause__ = ssl.SSLEOFError()
        with (
            patch.object(connection, "windows_route", return_value="running"),
            patch("connection.time.sleep"),
        ):
            self.assertIn("aTrust", connection.error_hint(err))
            self.assertNotIn("证书", connection.error_hint(err))
            self.assertNotIn("private", connection.error_hint(err))
            read = Mock(side_effect=[err, 123])
            self.assertEqual(connection.retry_read(read), 123)
            self.assertEqual(read.call_count, 2)
        with patch.object(
            httpx, "Client", side_effect=httpx.ConnectError("UNEXPECTED_EOF_WHILE_READING")
        ):
            self.assertEqual(
                connection.http_check("https://example.invalid", False), "TLS 连接提前中断"
            )

    def test_bad_cert_is_never_retried(self):
        error = httpx.ConnectError("private")
        error.__cause__ = ssl.SSLCertVerificationError()
        read = Mock(side_effect=error)
        with self.assertRaises(httpx.ConnectError):
            connection.retry_read(read)
        read.assert_called_once()
        self.assertIn("证书", connection.error_hint(error))

    @patch("connection.time.sleep")
    def test_stream_recovers_without_skipping_bytes(self, wait):
        client = Mock()
        client.stream.side_effect = [
            httpx.ReadTimeout("private"),
            contextlib.nullcontext(
                httpx.Response(206, headers={"Content-Range": "bytes 0-2/3"}, content=b"abc")
            ),
        ]
        with stream_audio.RemoteMovie(client, "https://example.invalid/") as movie:
            self.assertEqual(movie.read(), b"abc")
        wait.assert_called_once()

    @patch("connection.time.sleep")
    def test_subtitle_disconnect_does_not_trigger_whisper(self, wait):
        client = FakeCampus()
        client.subtitle = Mock(side_effect=httpx.ConnectError("private"))
        with tempfile.TemporaryDirectory() as tmp, patch("media.transcribe") as asr:
            with self.assertRaises(httpx.ConnectError):
                campus.capture(client, {"courseId": 1}, Path(tmp), "unused")
            self.assertEqual(client.subtitle.call_count, 3)
            self.assertEqual(wait.call_count, 2)
            asr.assert_not_called()


class Download(unittest.TestCase):
    url = "https://test.seu.edu.cn/mock.mp4?example=private"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dest = Path(tmp.name) / "movie.mp4"
        self.dest.write_bytes(b"old")
        sleep = patch("connection.time.sleep")
        sleep.start()
        self.addCleanup(sleep.stop)

    @staticmethod
    def response(code, data, **headers):
        return contextlib.nullcontext(httpx.Response(code, content=data, headers=headers))

    def partial(self):
        with (
            patch.object(
                httpx,
                "stream",
                side_effect=[
                    self.response(200, b"abc", etag='"test"', **{"content-length": "6"}),
                    httpx.ReadTimeout("private"),
                    httpx.ReadTimeout("private"),
                ],
            ),
            self.assertRaises(httpx.ReadTimeout),
        ):
            campus.download(self.url, self.dest)
        self.assertEqual(self.dest.read_bytes(), b"old")
        self.assertNotIn("private", next(self.dest.parent.glob("*.json")).read_text("utf-8"))

    def test_resume_with_renewed_address(self):
        self.partial()
        response = self.response(206, b"def", etag='"test"', **{"content-range": "bytes 3-5/6"})
        with patch.object(httpx, "stream", return_value=response) as request:
            campus.download(self.url + "2", self.dest)
        opts = request.call_args.kwargs
        self.assertEqual(opts["headers"]["Range"], "bytes=3-")
        self.assertEqual(opts["headers"]["If-Range"], '"test"')
        self.assertFalse(opts["follow_redirects"] or opts["trust_env"])
        self.assertEqual(self.dest.read_bytes(), b"abcdef")
        self.assertEqual(list(self.dest.parent.iterdir()), [self.dest])

    def test_changed_representation_restarts(self):
        self.partial()
        with patch.object(
            httpx,
            "stream",
            side_effect=[
                self.response(206, b"bad", etag='"other"', **{"content-range": "bytes 3-5/6"}),
                self.response(200, b"new"),
            ],
        ) as request:
            campus.download(self.url, self.dest)
        self.assertNotIn("Range", request.call_args.kwargs["headers"])
        self.assertEqual(self.dest.read_bytes(), b"new")

    def test_range_ignored_replaces_partial(self):
        self.partial()
        with patch.object(httpx, "stream", return_value=self.response(200, b"full")):
            campus.download(self.url, self.dest)
        self.assertEqual(self.dest.read_bytes(), b"full")

    def test_forbidden_does_not_follow_or_retry(self):
        with patch.object(httpx, "stream", return_value=self.response(403, b"private")) as request:
            with self.assertRaisesRegex(ValueError, "403"):
                campus.download(self.url, self.dest)
        request.assert_called_once()
        self.assertEqual(self.dest.read_bytes(), b"old")

    def test_reject_nonstandard_port(self):
        with self.assertRaises(ValueError):
            campus.check_media_url("https://test.seu.edu.cn:8443/a")


class SingleLesson(unittest.TestCase):
    def test_selected_root_isolated_and_resumable(self):
        from seudaily.service import CourseService

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "单节 输出"
            with (
                patch.dict(os.environ, {}),
                patch.object(Path, "home", return_value=Path(tmp)),
                patch.object(CourseService, "_http", return_value=FakeCampus()),
                patch.object(CourseService, "authorize", return_value={"status": "authorized"}),
                patch.object(sys, "argv", ["sample.py", "示例", "王老师", "--root", str(folder)]),
                patch("builtins.input", side_effect=["1", "1", "2"]),
                patch.object(
                    campus,
                    "download",
                    side_effect=lambda url, path: shutil.copyfile(LESSON / "audio.m4a", path),
                ) as get,
            ):
                sample.sample()
                sample.sample()
                with self.assertRaisesRegex(ValueError, "课次"):
                    sample.sample()
                get.assert_called_once()
            self.assertTrue((folder / "index.html").is_file())
            self.assertTrue((folder / "单节课堂资料.zip").is_file())
            self.assertEqual(len(list((folder / "lessons").iterdir())), 1)

    def test_restricted_page_is_not_an_extra_source(self):
        import study
        from test_study import DEMO

        block = study.collect(DEMO)[0]
        answer = block["analysis"]
        answer["extra"] = [{"quote": block["rows"][0]["text"], "detail": "示例"}]
        with self.assertRaisesRegex(ValueError, "补充"):
            study.validate(dict(block, referenceOnly=True), answer)

    def test_denied_media_stops_before_another_stream(self):
        client = FakeCampus()
        client.play = lambda cid: {
            "courseVodViewList": [{"url": Download.url, "viewNum": n} for n in (3, 5)]
        }
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(httpx, "stream", return_value=Download.response(403, b"")) as get,
            self.assertRaises(connection.MediaDenied),
        ):
            campus.capture(client, {"courseId": 1}, Path(tmp), "unused")
        get.assert_called_once()


class Files(unittest.TestCase):
    def test_unicode_spaces_pdf_and_audio(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "中文用户 资料" / "第一讲"
            dest.mkdir(parents=True)
            shutil.copyfile(LESSON / "slides.pdf", dest / "slides.pdf")
            self.assertGreater(media.audio(LESSON / "audio.m4a", dest), 1)
            self.assertEqual(len(media.render(dest)), 2)
            self.assertTrue((dest / "p001.jpg").is_file())
            (dest / "slides.pdf").unlink()
            (dest / "audio.m4a").unlink()

    def test_locked_file_preserves_previous_copy(self):
        with tempfile.TemporaryDirectory() as tmp, patch("media.time.sleep"):
            target = Path(tmp) / "笔记.json"
            media.write(target, ["甲"])
            with (
                patch.object(Path, "replace", side_effect=PermissionError) as replace,
                self.assertRaises(PermissionError),
            ):
                media.write(target, ["乙"])
            self.assertEqual(replace.call_count, 4)
            self.assertEqual(media.read(target), ["甲"])
            self.assertEqual(list(target.parent.iterdir()), [target])

    def test_encode_failure_removes_temporary(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("media.ffmpeg_exe", return_value="fake"),
            patch("media.run", side_effect=OSError),
        ):
            with self.assertRaises(OSError):
                media.audio(LESSON / "audio.m4a", Path(tmp))
            self.assertFalse(list(Path(tmp).iterdir()))

    @unittest.skipUnless(os.name == "nt", "Windows file-sharing semantics")
    def test_windows_real_file_lock(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "课堂 手记.json"
            media.write(path, ["上次完成"])
            with path.open("rb") as handle, self.assertRaises(PermissionError):
                self.assertTrue(handle.read())
                media.write(path, ["中途失败"])
            self.assertEqual(media.read(path), ["上次完成"])
            self.assertEqual(list(path.parent.iterdir()), [path])
            media.write(path, ["重试成功"])
            self.assertEqual(media.read(path), ["重试成功"])

    def test_utf8_bom(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "字幕.json"
            path.write_text('["中文"]', encoding="utf-8-sig")
            self.assertEqual(media.read(path), ["中文"])

    @unittest.skipUnless(os.name == "nt", "Windows paths")
    def test_windows_invalid_names_and_long_path(self):
        for name in ("CON", "com1.txt", "x.", "aux ", "NUL", "bad|name", "课" * 249):
            with self.assertRaises(ValueError):
                media.course_path(Path.cwd(), name)
        self.assertNotEqual(media.folder_name("长" * 90, "甲"), media.folder_name("长" * 90, "乙"))

    @unittest.skipUnless(os.name == "nt", "Windows CMD")
    def test_cmd_uses_existing_environment_without_launcher(self):
        import venv

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "复用 环境"
            folder.mkdir()
            venv.create(folder / ".sample-venv", with_pip=False)
            for file in ("start.cmd", "start.py"):
                shutil.copy(BASE / file, folder / file)
            shutil.copytree(BASE / "scripts", folder / "scripts")
            env = dict(
                os.environ,
                PATH=str(Path(os.environ["SystemRoot"]) / "System32"),
                LocalAppData=tmp,
                ProgramFiles=tmp,
            )
            result = subprocess.run(
                ["cmd.exe", "/d", "/c", "start.cmd", "--help"],
                cwd=folder,
                capture_output=True,
                timeout=30,
                check=True,
                env=env,
            )
            self.assertIn("云课堂", result.stdout.decode("utf-8"))

    @unittest.skipUnless(os.name == "nt", "Windows CMD")
    def test_cmd_help_in_chinese_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "课堂 手记"
            folder.mkdir()
            for file in ("start.cmd", "start.py"):
                shutil.copy(BASE / file, folder / file)
            shutil.copytree(BASE / "scripts", folder / "scripts")
            result = subprocess.run(
                ["cmd.exe", "/d", "/c", "start.cmd", "--help"],
                cwd=folder,
                capture_output=True,
                timeout=30,
                check=True,
            )
            self.assertIn("云课堂", result.stdout.decode("utf-8"))
            self.assertFalse((folder / ".sample-venv").exists())
