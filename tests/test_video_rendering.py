"""Offline FFmpeg rendering compatibility tests."""

import ast
import json
import os
import shutil
import struct
import subprocess
import tempfile
import unittest

from pathlib import Path
from types import SimpleNamespace


ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(
    shutil.which("ffmpeg") and shutil.which("ffprobe"),
    "FFmpeg and ffprobe are required",
)
class VideoRenderingTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(
            prefix="chizzify-render-regression-"
        )
        cls.addClassCleanup(cls.temp.cleanup)

        cls.root = Path(cls.temp.name)
        cls.music = cls.root / "background.mp3"

        cls.ffmpeg(
            "-f", "lavfi",
            "-i",
            "sine=frequency=220:sample_rate=44100",
            "-t", "5",
            "-c:a", "libmp3lame",
            cls.music,
        )

        source = (
            ROOT / "src" / "pipeline.py"
        ).read_text(encoding="utf-8")

        tree = ast.parse(source)

        names = {
            "get_duration",
            "assemble_video_with_ffmpeg",
        }

        nodes = [
            node for node in tree.body
            if isinstance(node, ast.FunctionDef)
            and node.name in names
        ]

        if len(nodes) != 2:
            raise AssertionError(
                "Rendering functions not found"
            )

        cls.module = ast.Module(
            body=nodes,
            type_ignores=[],
        )

    @staticmethod
    def ffmpeg(*args):
        subprocess.run(
            [
                "ffmpeg", "-y",
                "-hide_banner",
                "-loglevel", "error",
                *map(str, args),
            ],
            check=True,
            timeout=120,
        )

    def mp4_boxes(self, path):
        total = path.stat().st_size
        boxes = []

        with path.open("rb") as f:
            while f.tell() < total:
                offset = f.tell()
                header = f.read(8)

                self.assertEqual(len(header), 8)

                size, kind = struct.unpack(
                    ">I4s", header
                )

                header_size = 8

                if size == 1:
                    extended = f.read(8)
                    self.assertEqual(len(extended), 8)

                    size = struct.unpack(
                        ">Q", extended
                    )[0]

                    header_size = 16

                elif size == 0:
                    size = total - offset

                self.assertGreaterEqual(
                    size, header_size
                )

                self.assertLessEqual(
                    offset + size, total
                )

                boxes.append(kind.decode("ascii"))

                f.seek(offset + size)

        return boxes

    def validate_video(self, path, width, height):

        self.assertTrue(path.is_file())
        self.assertGreater(path.stat().st_size, 0)

        result = subprocess.check_output(
            [
                "ffprobe",
                "-v", "error",
                "-show_streams",
                "-show_format",
                "-of", "json",
                str(path),
            ],
            timeout=60,
        )

        info = json.loads(result)

        videos = [
            s for s in info["streams"]
            if s["codec_type"] == "video"
        ]

        audios = [
            s for s in info["streams"]
            if s["codec_type"] == "audio"
        ]

        self.assertEqual(len(videos), 1)
        self.assertEqual(len(audios), 1)

        video = videos[0]
        audio = audios[0]

        self.assertEqual(
            video["codec_name"], "h264"
        )

        self.assertEqual(
            video["pix_fmt"], "yuv420p"
        )

        self.assertEqual(video["width"], width)
        self.assertEqual(video["height"], height)

        self.assertEqual(
            video["r_frame_rate"], "30/1"
        )

        self.assertEqual(
            audio["codec_name"], "aac"
        )

        self.assertEqual(audio["profile"], "LC")

        self.assertEqual(
            audio["sample_rate"], "48000"
        )

        self.assertEqual(audio["channels"], 2)

        duration = float(
            info["format"]["duration"]
        )

        self.assertGreaterEqual(duration, 3.5)
        self.assertLessEqual(duration, 4.5)

        boxes = self.mp4_boxes(path)

        self.assertIn("moov", boxes)
        self.assertIn("mdat", boxes)

        self.assertLess(
            boxes.index("moov"),
            boxes.index("mdat"),
        )

        subprocess.run(
            [
                "ffmpeg",
                "-v", "error",
                "-xerror",
                "-i", str(path),
                "-f", "null", "-",
            ],
            check=True,
            timeout=120,
        )

    def render(self, width, height, voice, bgm):

        folder = self.root / self._testMethodName
        folder.mkdir()

        config = {
            "short": {"enabled": False},
            "long": {"enabled": False},
            "audio": {
                "voice_volume": voice,
                "bgm_enabled": bgm,
                "bgm_volume_short": 20,
                "bgm_volume_long": 20,
            },
        }

        capstyle = SimpleNamespace(
            load_look=lambda: config,
            bgm_path=lambda: str(self.music),
            mix_filter=lambda v, m: (
                f"[0:a]volume={v / 100}[voice];"
                f"[1:a]volume={m / 100}[music];"
                "[voice][music]"
                "amix=inputs=2:duration=first:"
                "normalize=0[aout]"
            ),
        )

        namespace = {
            "os": os,
            "subprocess": subprocess,
            "capstyle": capstyle,
            "FONTS_DIR": str(folder / "fonts"),
        }

        exec(
            compile(
                self.module,
                "src/pipeline.py",
                "exec",
            ),
            namespace,
        )

        for scene in (1, 2):

            color = (
                "blue" if scene == 1 else "green"
            )

            self.ffmpeg(
                "-f", "lavfi",
                "-i",
                f"color=c={color}:s={width}x{height}",
                "-frames:v", "1",
                "-threads", "1",
                folder / f"scene_{scene}.jpg",
            )

            self.ffmpeg(
                "-f", "lavfi",
                "-i",
                f"sine=frequency={440 * scene}:"
                "sample_rate=24000",
                "-t", "2",
                "-ac", "1",
                "-c:a", "libmp3lame",
                folder / f"scene_{scene}.mp3",
            )

        output = folder / "final.mp4"

        namespace["assemble_video_with_ffmpeg"](
            num_scenes=2,
            output_dir=str(folder),
            final_output=str(output),
            size=(width, height),
            captions=False,
            fps=30,
        )

        self.validate_video(
            output, width, height
        )

    def test_portrait_original_narration(self):
        self.render(360, 640, 100, False)

    def test_portrait_adjusted_narration(self):
        self.render(360, 640, 65, False)

    def test_portrait_background_music(self):
        self.render(360, 640, 100, True)

    def test_landscape_original_narration(self):
        self.render(640, 360, 100, False)

    def test_landscape_adjusted_narration(self):
        self.render(640, 360, 65, False)

    def test_landscape_background_music(self):
        self.render(640, 360, 100, True)


if __name__ == "__main__":
    unittest.main()
