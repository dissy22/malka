import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication, QMessageBox

from malka.config import config
from malka.db import get_album_tracks
from malka.scanner import LibraryScanner
from malka.tags import write_tags
from malka.ui.main_window import MainWindow
from tests.test_core import create_dummy_mp3

app = QApplication.instance() or QApplication([])


class TestTrackRemoval(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="malka_remove_"))
        self.lib = self.tmp / "lib"
        album_dir = self.lib / "Artist" / "2020 - Album"
        album_dir.mkdir(parents=True)
        self.files = []
        for index, title in enumerate(("One", "Two"), start=1):
            path = album_dir / f"{index:02d}. {title}.mp3"
            create_dummy_mp3(path)
            write_tags(
                str(path), title=title, artist="Artist", album_artist="Artist",
                album="Album", year="2020", genre="Rock", track_no=str(index),
            )
            self.files.append(path)
        config.set_library_paths([str(self.lib)])
        self.win = MainWindow(check_first_launch=False)
        self.win.libs.reload()
        LibraryScanner(
            str(self.lib), str(self.win.libs.libraries[0].db_path), force_rescan=True
        ).run()
        self.video = album_dir / "01. One-vid.mp4"
        self.video.write_bytes(b"video")
        self.win.refresh_library_view()
        self.win._on_album_clicked(self.win.all_albums_cache[0])
        app.processEvents()

    def tearDown(self):
        try:
            self.win.close()
        finally:
            config.set_library_paths([])
            app.processEvents()

    def test_remove_track_via_context_menu(self):
        tracks = get_album_tracks(self.win.db_conn, "Album", "Artist")
        self.assertEqual(len(tracks), 2)
        target = tracks[0]
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes), \
                patch("malka.ui.main_window.move_to_recycle_bin",
                      side_effect=lambda p: (os.remove(p), True)[1]):
            self.win._on_remove_track(target)
            app.processEvents()

        remaining = get_album_tracks(self.win.db_conn, "Album", "Artist")
        self.assertEqual([t["title"] for t in remaining], ["Two"])
        self.assertEqual(len(self.win.album_detail_view.track_rows), 1)
        self.assertFalse(self.files[0].exists())
        self.assertFalse(self.video.exists())

    def test_remove_last_track_falls_back_to_album_list(self):
        tracks = get_album_tracks(self.win.db_conn, "Album", "Artist")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes), \
                patch("malka.ui.main_window.move_to_recycle_bin",
                      side_effect=lambda p: (os.remove(p), True)[1]):
            for track in tracks:
                self.win._on_remove_track(track)
                app.processEvents()

        self.assertEqual(get_album_tracks(self.win.db_conn, "Album", "Artist"), [])
        self.assertNotEqual(self.win.current_view, "album_detail")


if __name__ == "__main__":
    unittest.main()
