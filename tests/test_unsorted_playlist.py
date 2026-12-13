import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication, QMessageBox

from malka.config import config
from malka.db import get_all_albums, sort_albums
from malka.scanner import LibraryScanner
from malka.tags import write_tags
from malka.ui.main_window import MainWindow
from tests.test_core import create_dummy_mp3

app = QApplication.instance() or QApplication([])


class TestUnsortedAlbum(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="malka_unsorted_ui_"))
        self.lib = self.tmp / "lib"
        folder = self.lib / "Artist" / "2020 - Album"
        folder.mkdir(parents=True)
        self.audio = folder / "01. Song.mp3"
        create_dummy_mp3(self.audio)
        write_tags(str(self.audio), title="Song", artist="Artist",
                   album_artist="Artist", album="Album", year="2020",
                   genre="Rock", track_no="1")
        unsorted = self.lib / "Various Artists" / "Unknown - Unsorted tracks"
        unsorted.mkdir(parents=True)
        # Deliberately not the canonical "<track_no>. <title>" name: that must
        # make is_organized false even though the folder is the canonical one.
        self.loose = unsorted / "loose song.mp3"
        create_dummy_mp3(self.loose)
        write_tags(str(self.loose), title="Loose", artist="Someone",
                   album_artist="Various Artists", album="Unsorted tracks",
                   year="", genre="Pop", track_no="1")
        config.set_library_paths([str(self.lib)])
        self.win = MainWindow(check_first_launch=False)
        self.win.libs.reload()
        LibraryScanner(str(self.lib), str(self.win.libs.libraries[0].db_path),
                       force_rescan=True).run()
        self.win.refresh_library_view()

    def tearDown(self):
        try:
            self.win.close()
        finally:
            config.set_library_paths([])

    def test_unsorted_is_always_first(self):
        for mode in ("artist_year", "year_asc", "year_desc", "title_asc", "title_desc"):
            albums = sort_albums(list(self.win.all_albums_cache), mode)
            self.assertEqual(albums[0]["album"], "Unsorted tracks", mode)
        self.assertTrue(self.win.all_albums_cache[0].get("is_unsorted"))

    def test_unsorted_context_menu_clears_instead_of_removing(self):
        card = self.win._create_album_card(self.win.all_albums_cache[0])
        labels = [a.text() for a in card.build_context_menu().actions()]
        self.assertIn("Delete all tracks", labels)
        self.assertNotIn("Remove album", labels)

    def test_unsorted_cover_is_the_music_icon(self):
        card = self.win._create_album_card(self.win.all_albums_cache[0])
        self.assertTrue(card.cover_path.endswith("Music_Icon.svg.webp"))

    def test_artist_page_unsorted_card_without_flag_uses_icon(self):
        from malka.ui.album_card import AlbumCard

        album = {
            "album": "Unsorted tracks",
            "album_artist": "Various Artists",
            "display_artist": "Various Artists",
            "year": "",
            "track_count": 1,
            "cover_path": "/tmp/some-cover.jpg",
        }
        card = AlbumCard(album, db_conn=self.win.db_conn)
        try:
            self.assertTrue(card.is_unsorted)
            self.assertTrue(card.cover_path.endswith("Music_Icon.svg.webp"))
        finally:
            card.deleteLater()

    def test_unsorted_organize_action_is_enabled(self):
        card = self.win._create_album_card(self.win.all_albums_cache[0])
        menu = card.build_context_menu()
        action = next(a for a in menu.actions() if a.text() == "Organize album files")
        self.assertTrue(action.isEnabled())

    def test_delete_all_tracks_keeps_unsorted_album(self):
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes), \
                patch("malka.ui.main_window.move_to_recycle_bin",
                      side_effect=lambda p: (os.remove(p), True)[1]):
            self.win._on_clear_unsorted_album("Unsorted tracks", "Various Artists")
        unsorted = [a for a in self.win.all_albums_cache
                    if a.get("album") == "Unsorted tracks"
                    and a.get("album_artist") == "Various Artists"]
        self.assertEqual(len(unsorted), 1)
        self.assertEqual(unsorted[0]["track_count"], 0)

    def test_window_cannot_shrink_below_sidebar_minimum(self):
        self.assertGreaterEqual(self.win.minimumHeight(), 820)


class TestPlaylistPage(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="malka_playlist_ui_"))
        self.lib = self.tmp / "lib"
        folder = self.lib / "Artist" / "2020 - Album"
        folder.mkdir(parents=True)
        self.files = []
        for index, title in enumerate(("One", "Two"), start=1):
            path = folder / f"{index:02d}. {title}.mp3"
            create_dummy_mp3(path)
            write_tags(str(path), title=title, artist="Artist",
                       album_artist="Artist", album="Album", year="2020",
                       genre="Rock", track_no=str(index))
            self.files.append(path)
        config.set_library_paths([str(self.lib)])
        self.win = MainWindow(check_first_launch=False)
        self.win.libs.reload()
        LibraryScanner(str(self.lib), str(self.win.libs.libraries[0].db_path),
                       force_rescan=True).run()
        self.win.refresh_library_view()
        self.playlist = self.win.libs.create_playlist("My Mix")
        self.win.libs.add_tracks_to_playlist(self.playlist["uid"], [
            {"title": "One", "artist": "Artist", "album": "Album", "file_path": str(self.files[0])},
            {"title": "Two", "artist": "Artist", "album": "Album", "file_path": str(self.files[1])},
        ])

    def tearDown(self):
        try:
            self.win.close()
        finally:
            config.set_library_paths([])

    def test_playlist_opens_as_album_page(self):
        self.win._on_playlist_clicked(self.playlist)
        view = self.win.album_detail_view
        self.assertEqual(self.win.current_view, "playlist_detail")
        self.assertEqual(view.category_label.text(), "PLAYLIST")
        self.assertEqual(view.title_label.text(), "My Mix")
        self.assertEqual(len(view.track_rows), 2)
        self.assertIn("Play playlist", view.btn_play_album.text())

    def test_remove_from_playlist_does_not_delete_file(self):
        self.win._on_playlist_clicked(self.playlist)
        view = self.win.album_detail_view
        self.win._on_remove_playlist_track(view.track_rows[0].track)
        self.assertEqual(len(self.win.libs.get_playlist_tracks(self.playlist["uid"])), 1)
        self.assertTrue(self.files[0].exists())


class TestNoAutomaticScanOnLibraryAdd(unittest.TestCase):
    def test_adding_empty_library_starts_only_initial_scan(self):
        tmp = Path(tempfile.mkdtemp(prefix="malka_add_scan_"))
        lib = tmp / "lib"
        (lib / ".malka").mkdir(parents=True)
        config.set_library_paths([str(lib)])
        win = MainWindow(check_first_launch=False)
        try:
            with patch.object(win, "start_scanning") as scanning:
                win._on_libraries_added([str(lib)])
                app.processEvents()
            scanning.assert_called_once()
        finally:
            win.close()
            config.set_library_paths([])

    def test_adding_populated_library_does_not_scan(self):
        from malka.db import init_db
        from malka.scanner import LibraryScanner
        from tests.test_core import create_dummy_mp3
        from malka.tags import write_tags

        tmp = Path(tempfile.mkdtemp(prefix="malka_add_populated_"))
        lib = tmp / "lib"
        album = lib / "Artist" / "2020 - Album"
        album.mkdir(parents=True)
        audio = album / "01. Song.mp3"
        create_dummy_mp3(audio)
        write_tags(str(audio), title="Song", artist="Artist",
                   album_artist="Artist", album="Album", year="2020",
                   genre="Rock", track_no="1")
        db = lib / ".malka" / "library.db"
        init_db(str(db))
        LibraryScanner(str(lib), str(db), force_rescan=True).run()
        config.set_library_paths([str(lib)])
        win = MainWindow(check_first_launch=False)
        try:
            with patch.object(win, "start_scanning") as scanning:
                win._on_libraries_added([str(lib)])
                app.processEvents()
            scanning.assert_not_called()
        finally:
            win.close()
            config.set_library_paths([])


class TestStartupDoesNotScan(unittest.TestCase):
    def test_existing_empty_library_is_not_scanned_automatically(self):
        import time
        tmp = Path(tempfile.mkdtemp(prefix="malka_no_autoscan_"))
        lib = tmp / "lib"
        (lib / ".malka").mkdir(parents=True)
        config.set_library_paths([str(lib)])
        win = MainWindow(check_first_launch=True)
        try:
            end = time.time() + 0.6
            while time.time() < end:
                app.processEvents()
                time.sleep(0.02)
            self.assertTrue(
                win.scanner_thread is None
                or not win.scanner_thread.isRunning()
            )
        finally:
            win.close()
            config.set_library_paths([])
