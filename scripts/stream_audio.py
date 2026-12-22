"""Extract audio from an authorized MP4 in bounded memory without saving the video."""

import io
import os
import re

import httpx
from connection import MediaDenied, retry_read
from media import atomic_output, course_path


class RemoteMovie(io.RawIOBase):
    """Seekable reader for MP4 files whose table of contents can be at the end."""

    chunk_size = 4 * 1024 * 1024

    def __init__(self, client, url):
        super().__init__()
        self.client = client
        self.url = url
        self.pos = self.offset = 0
        self.size = None
        self.cache = self._read_range(0)

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, offset, whence=os.SEEK_SET):
        if whence not in (os.SEEK_SET, os.SEEK_CUR, os.SEEK_END):
            raise ValueError("不支持该定位方式")
        pos = (0, self.pos, self.size)[whence] + offset
        if pos < 0:
            raise ValueError("定位超出文件范围")
        self.pos = pos
        return pos

    def _read_range(self, start):
        return retry_read(self._request, start)

    def _request(self, start):
        stop = start + self.chunk_size - 1
        headers = {"Range": f"bytes={start}-{stop}", "Accept-Encoding": "identity"}
        with self.client.stream(
            "GET", self.url, headers=headers, follow_redirects=False
        ) as response:
            match = re.fullmatch(
                r"bytes (\d+)-(\d+)/(\d+)", response.headers.get("content-range", "")
            )
            if response.status_code in (401, 403):
                raise MediaDenied(f"媒体响应 {response.status_code}，请重新查询回放并核对授权。")
            if response.status_code != 206 or not match:
                raise ValueError("该回放不支持分段读取")
            first, last, total = map(int, match.groups())
            if (
                first != start
                or last != min(stop, total - 1)
                or total <= start
                or self.size not in (None, total)
            ):
                raise ValueError("回放分段范围不一致")
            self.size = total
            data = bytearray()
            for chunk in response.iter_bytes(65536):
                data.extend(chunk)
                if len(data) > last - first + 1:
                    raise ValueError("分段超出预期长度")
            if len(data) != last - first + 1:
                raise ValueError("回放分段不完整")
            return data

    def readinto(self, buf):
        if self.pos >= self.size or not len(buf):
            return 0
        if not self.offset <= self.pos < self.offset + len(self.cache):
            self.cache = self._read_range(self.pos)
            self.offset = self.pos
        start = self.pos - self.offset
        n = min(len(buf), len(self.cache) - start)
        buf[:n] = self.cache[start : start + n]
        self.pos += n
        return n


def extract(url, d, proxy):
    import av

    output = course_path(d, "audio.m4a")
    with atomic_output(output) as path:
        with (
            httpx.Client(proxy=proxy, timeout=90, trust_env=False) as client,
            RemoteMovie(client, url) as movie,
            av.open(movie, mode="r", format="mp4") as source,
        ):
            if not source.streams.audio:
                raise ValueError("回放没有音轨")
            stream = source.streams.audio[0]
            expected = float(stream.duration * stream.time_base) if stream.duration else None
            samples = 0
            with av.open(str(path), mode="w", format="mp4") as dest:
                track = dest.add_stream("aac", rate=24000)
                codec = track.cctx if hasattr(track, "cctx") else track.codec_context
                codec.layout = "mono"
                codec.bit_rate = 64000
                convert = av.AudioResampler(format="fltp", layout="mono", rate=24000)
                for frame in source.decode(stream):
                    for mono in convert.resample(frame):
                        samples += mono.samples
                        for packet in track.encode(mono):
                            dest.mux(packet)
                for mono in convert.resample(None):
                    samples += mono.samples
                    for packet in track.encode(mono):
                        dest.mux(packet)
                for packet in track.encode(None):
                    dest.mux(packet)
            if not samples or (
                expected and abs(samples / 24000 - expected) > max(2, expected * 0.005)
            ):
                raise ValueError("回放音轨时长不完整")
