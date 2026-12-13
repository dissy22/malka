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


class TestRestrictedAnalysis(unittest.TestCase):
    def test_dropped_file_keeps_its_own_cover_and_album(self):
        from PIL import Image
        from malka.db import init_schema
        from malka.importer import analyze_import_folder
        from tests.test_core import create_dummy_mp3
        from malka.tags import write_tags
        import sqlite3

        tmp = Path(tempfile.mkdtemp(prefix="malka_restrict_"))
        folder = tmp / "down"
        folder.mkdir()
        target = folder / "target.mp3"
        decoy = folder / "decoy.mp3"
        create_dummy_mp3(target)
        create_dummy_mp3(decoy)
        cover_target = tmp / "target.jpg"
        cover_decoy = tmp / "decoy.jpg"
        Image.new("RGB", (200, 200), (10, 120, 30)).save(cover_target)
        Image.new("RGB", (200, 200), (200, 20, 20)).save(cover_decoy)
        write_tags(str(target), title="Target", artist="A", album_artist="A",
                   album="Target Album", year="2020", genre="Rock", track_no="1",
                   new_cover_path=str(cover_target))
        write_tags(str(decoy), title="Decoy", artist="B", album_artist="B",
                   album="Decoy Album", year="1999", genre="Pop", track_no="1",
                   new_cover_path=str(cover_decoy))

        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        init_schema(conn)
        analysis = analyze_import_folder(str(folder), conn, only_files=[str(target)])
        self.assertEqual(len(analysis.tracks), 1)
        self.assertEqual(analysis.tracks[0]["title"], "Target")
        self.assertEqual(analysis.album, "Target Album")
        self.assertTrue(analysis.cover_cache_path)
        with open(analysis.cover_cache_path, "rb") as f:
            cached = f.read()
        self.assertEqual(cached, Path(cover_target).read_bytes())


class TestVideoImportDialog(unittest.TestCase):
    def _analysis(self):
        from malka.importer import ImportAnalysisResult
        from malka.library import UNSORTED_ALBUM, UNSORTED_ARTIST

        return ImportAnalysisResult(
            variant=1, album=UNSORTED_ALBUM, album_artist=UNSORTED_ARTIST,
            year="", genre="",
            tracks=[{
                "title": "Some track", "artist": "Some Artist",
                "album": UNSORTED_ALBUM, "album_artist": UNSORTED_ARTIST,
                "track_no": "1", "source_path": "/tmp/fake.mp4",
                "file_path": "/tmp/fake.mp4", "has_cover": 0,
                "cover_cache_path": "", "duration": 10.0,
            }],
        )

    def test_single_import_button_and_question(self):
        from PyQt6.QtWidgets import QPushButton
        from malka.ui.import_dialog import ImportDialog

        dlg = ImportDialog(self._analysis(), unsorted=True, video_mode=True)
        texts = [b.text() for b in dlg.findChildren(QPushButton)]
        self.assertIn("Import to Library", texts)
        self.assertNotIn("Import only audio track", texts)
        self.assertNotIn("Import audio and video", texts)

        import malka.ui.video_mode_dialog as vmd

        original = vmd.choose_video_import_mode
        vmd.choose_video_import_mode = lambda parent=None, theme=None: True
        try:
            dlg._on_import_clicked()
        finally:
            vmd.choose_video_import_mode = original
        self.assertTrue(dlg.include_video)
        album, _tracks = dlg.get_result_data()
        self.assertTrue(album["is_video_import"])
        self.assertTrue(album["include_video"])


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
        video_labels = [
            label for label in row.findChildren(QLabel)
            if "video version" in label.toolTip()
        ]
        self.assertTrue(video_labels)
        self.assertFalse(video_labels[0].pixmap().isNull())

    def test_cover_label_knows_about_video(self):
        from malka.ui.player_sidebar import VideoCoverLabel

        cover = VideoCoverLabel()
        cover.set_video_available(True)
        self.assertEqual(cover.cursor().shape(), cover.cursor().shape().PointingHandCursor)
        cover.set_video_available(False)
        self.assertEqual(cover.cursor().shape(), cover.cursor().shape().ArrowCursor)


if __name__ == "__main__":
    unittest.main()
