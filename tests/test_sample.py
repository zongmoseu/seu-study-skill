import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / "scripts"))
import media
import sample


class SingleLesson(unittest.TestCase):
    def test_pack_without_auth(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            d = root / "lessons" / "01"
            d.mkdir(parents=True)
            for p in [
                root / "course.json",
                d / "audio.m4a",
                d / "blocks.json",
                d / "cookies.json",
                d / "private.jpg",
                d / "p001.jpg",
                d / "other.log",
            ]:
                p.write_text("test")
            with zipfile.ZipFile(sample.package(root, d)) as z:
                self.assertEqual(
                    set(z.namelist()),
                    {
                        "course.json",
                        "lessons/01/audio.m4a",
                        "lessons/01/blocks.json",
                        "lessons/01/p001.jpg",
                    },
                )

    def test_without_ffprobe(self):
        src = BASE / "示例课程" / "lessons" / "第01讲"
        duration = media.audio(None, src)
        with patch.object(shutil, "which", return_value=None):
            self.assertAlmostEqual(duration, media.audio(None, src), delta=0.2)

    def test_ffmpeg_without_activation(self):
        from types import SimpleNamespace

        bundled = SimpleNamespace(get_ffmpeg_exe=lambda: "/bundled/ffmpeg")
        with patch.dict(sys.modules, {"imageio_ffmpeg": bundled}):
            with patch.object(shutil, "which", return_value=None):
                self.assertEqual(media.ffmpeg_exe(), "/bundled/ffmpeg")
            with patch.object(shutil, "which", return_value="/bin/ffmpeg"):
                self.assertEqual(media.ffmpeg_exe(), "/bin/ffmpeg")

    def test_choice(self):
        with patch("builtins.input", return_value="2"):
            self.assertEqual(sample.pick([{"title": "a"}, {"title": "b"}], "课次")["title"], "b")
