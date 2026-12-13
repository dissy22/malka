import os
import subprocess
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication, QLabel

from malka.db import get_connection, init_db
from malka.importer import find_ffmpeg_executable
from malka.library import UNSORTED_ALBUM, UNSORTED_ARTIST, UNSORTED_FOLDER
from malka.tags import read_tags
from malka.video import (
    find_video_sibling,
    is_video_file,
    parse_video_name,
    probe_media,
    import_video_file,
)

app = QApplication.instance() or QApplication([])


def make_video(path: Path, seconds: int = 2) -> bool:
    ffmpeg = find_ffmpeg_executable()
    if not ffmpeg:
        return False
    cmd = [
        str(ffmpeg), "-y", "-loglevel", "error",
        "-f", "lavfi", "-i", f"testsrc2=size=320x240:rate=15:duration={seconds}",
        "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
        str(path),
    ]
    return subprocess.run(cmd, check=False, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL).returncode == 0


class TestVideoNames(unittest.TestCase):
    def test_artist_title_pattern(self):
        self.assertEqual(
            parse_video_name("Some Artist - Some track name.mp4"),
            ("Some Artist", "Some track name"),
        )

    def test_fallback_to_file_stem(self):
        self.assertEqual(parse_video_name("Loose track.mp4"), ("", "Loose track"))

    def test_first_dash_splits(self):
        self.assertEqual(parse_video_name("A - B - C.mkv"), ("A", "B - C"))

    def test_video_extensions(self):
        self.assertTrue(is_video_file("clip.MP4"))
        self.assertTrue(is_video_file("clip.mkv"))
        self.assertFalse(is_video_file("song.flac"))


class TestVideoSibling(unittest.TestCase):
    def test_finds_vid_sibling(self):
        tmp = Path(tempfile.mkdtemp(prefix="malka_vid_sib_"))
        audio = tmp / "05. Some track.m4a"
        audio.write_bytes(b"x")
        (tmp / "05. Some track-vid.mp4").write_bytes(b"x")
        self.assertEqual(find_video_sibling(audio), tmp / "05. Some track-vid.mp4")

    def test_missing_sibling(self):
        tmp = Path(tempfile.mkdtemp(prefix="malka_vid_sib2_"))
        audio = tmp / "06. No video.m4a"
        audio.write_bytes(b"x")
        self.assertIsNone(find_video_sibling(audio))


class TestVideoImport(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="malka_vid_imp_"))
        self.lib = self.tmp / "lib"
        self.lib.mkdir()
        self.video = self.tmp / "Some Artist - Some track name.mp4"
        if not make_video(self.video):
            self.skipTest("FFmpeg with libx264 is not available")

    def _conn(self):
        db = self.lib / ".malka" / "library.db"
        init_db(str(db))
        return get_connection(str(db))

    def test_probe_media(self):
        info = probe_media(self.video)
        self.assertTrue(info["has_audio"])
        self.assertGreater(info["duration"], 0)

    def test_audio_only_import(self):
        conn = self._conn()
        try:
            ok, msg, audio = import_video_file(
                self.video, "Some track name", "Some Artist", 5,
                self.lib, conn, include_video=False,
            )
            self.assertTrue(ok, msg)
            self.assertEqual(audio.name, "05. Some track name.m4a")
            self.assertTrue(audio.exists())
            self.assertFalse((audio.parent / "05. Some track name-vid.mp4").exists())
            tags = read_tags(str(audio))
            self.assertEqual(tags["album"], UNSORTED_ALBUM)
            self.assertEqual(tags["album_artist"], UNSORTED_ARTIST)
            self.assertEqual(tags["track_no"], "05")
            self.assertTrue(tags["has_cover"])
            row = conn.execute("SELECT * FROM tracks").fetchone()
            self.assertEqual(row["album"], UNSORTED_ALBUM)
        finally:
            conn.close()

    def test_audio_and_video_import_keeps_original_video(self):
        conn = self._conn()
        try:
            ok, msg, audio = import_video_file(
                self.video, "Some track name", "Some Artist", 6,
                self.lib, conn, include_video=True,
            )
            self.assertTrue(ok, msg)
            video_copy = audio.with_name(audio.stem + "-vid" + self.video.suffix)
            self.assertTrue(video_copy.exists())
            self.assertEqual(video_copy.read_bytes(), self.video.read_bytes())
            self.assertEqual(find_video_sibling(audio), video_copy)
            self.assertEqual(
                sorted(p.name for p in (self.lib / UNSORTED_FOLDER).iterdir()),
                ["06. Some track name-vid.mp4", "06. Some track name.m4a"],
            )
        finally:
            conn.close()

    def test_track_row_shows_video_badge(self):
        from malka.ui.album_detail_view import TrackRowWidget

        tmp = Path(tempfile.mkdtemp(prefix="malka_vid_badge_"))
        audio = tmp / "07. With video.m4a"
        audio.write_bytes(b"x")
        (tmp / "07. With video-vid.mp4").write_bytes(b"x")
        row = TrackRowWidget(
            {"file_path": str(audio), "title": "With video", "artist": "A",
             "album_artist": "A"},
            album_artist="A",
        )
        texts = [label.text() for label in row.findChildren(QLabel)]
        self.assertIn("VIDEO", texts)

    def test_cover_label_knows_about_video(self):
        from malka.ui.player_sidebar import VideoCoverLabel

        cover = VideoCoverLabel()
        cover.set_video_available(True)
        self.assertEqual(cover.cursor().shape(), cover.cursor().shape().PointingHandCursor)
        cover.set_video_available(False)
        self.assertEqual(cover.cursor().shape(), cover.cursor().shape().ArrowCursor)


if __name__ == "__main__":
    unittest.main()
