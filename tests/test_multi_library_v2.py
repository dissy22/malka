import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication

from malka import config as config_module
from malka.config import config
from malka.db import get_album_tracks, get_all_albums, get_all_artists, get_connection, init_db, init_schema, set_artist_image
from malka.importer import analyze_import_folder, execute_import
from malka.library import (
    UNSORTED_ALBUM,
    UNSORTED_ARTIST,
    UNSORTED_FOLDER,
    LibraryManager,
)
from malka.tags import read_tags
from malka.ui.import_dialog import ImportDialog
from malka.ui.import_mode_dialog import ImportModeDialog, MODE_UNSORTED
from tests.test_core import create_dummy_mp3

app = QApplication.instance() or QApplication([])


def _track(path: Path, album: str = "Album", artist: str = "Artist", track_no: str = "1") -> dict:
    return {
        "file_path": str(path),
        "title": path.stem,
        "artist": artist,
        "album_artist": artist,
        "album": album,
        "year": "2020",
        "genre": "Rock",
        "track_no": track_no,
        "disc_no": "1",
        "disc_total": "1",
        "has_cover": 0,
        "cover_cache_path": None,
        "mtime": 1.0,
        "duration": 0.0,
        "bad_encoding": 0,
        "is_organized": 0,
    }


class TestPerLibraryDatabases(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="malka_v2_"))
        self.lib_a = self.tmp / "libA"
        self.lib_b = self.tmp / "libB"
        for lib in (self.lib_a, self.lib_b):
            (lib / "Artist").mkdir(parents=True)
        config.set_library_paths([str(self.lib_a), str(self.lib_b)])
        self.manager = LibraryManager()

    def tearDown(self):
        self.manager.close()
        config.set_library_paths([])

    def test_each_library_has_own_database_and_unsorted_folder(self):
        for lib in (self.lib_a, self.lib_b):
            self.assertTrue((lib / ".malka" / "library.db").exists())
            self.assertTrue((lib / UNSORTED_FOLDER).is_dir())

    def test_album_is_merged_from_all_libraries(self):
        self.manager.upsert_track(_track(self.lib_a / "a.mp3", track_no="1"))
        self.manager.upsert_track(_track(self.lib_b / "b.mp3", track_no="2"))
        self.manager.commit_all()

        albums = get_all_albums(self.manager.read_conn)
        self.assertEqual(len(albums), 1)
        self.assertEqual(albums[0]["track_count"], 2)
        tracks = get_album_tracks(self.manager.read_conn, "Album", "Artist")
        self.assertEqual(
            {Path(t["file_path"]).name for t in tracks}, {"a.mp3", "b.mp3"}
        )

    def test_first_library_wins_for_artist_image(self):
        first = self.tmp / "first.jpg"
        second = self.tmp / "second.jpg"
        set_artist_image(self.manager.libraries[0].conn, "Artist", str(first))
        set_artist_image(self.manager.libraries[1].conn, "Artist", str(second))
        self.manager.upsert_track(_track(self.lib_a / "a.mp3"))
        self.manager.commit_all()

        artists = get_all_artists(self.manager.read_conn)
        self.assertEqual(artists[0]["image_path"], str(first))

    def test_playlists_are_duplicated_to_every_library(self):
        playlist = self.manager.create_playlist("Mix")
        self.assertIsNotNone(playlist)
        self.manager.add_tracks_to_playlist(
            playlist["uid"], [_track(self.lib_a / "a.mp3")]
        )

        for lib in self.manager.libraries:
            count = lib.conn.execute("SELECT COUNT(*) FROM playlists").fetchone()[0]
            entries = lib.conn.execute("SELECT COUNT(*) FROM playlist_tracks").fetchone()[0]
            self.assertEqual(count, 1)
            self.assertEqual(entries, 1)

        self.manager.remove_playlist_track(playlist["uid"], 0)
        self.assertEqual(self.manager.get_playlist_tracks(playlist["uid"]), [])

        self.manager.delete_playlist(playlist["uid"])
        for lib in self.manager.libraries:
            self.assertEqual(lib.conn.execute("SELECT COUNT(*) FROM playlists").fetchone()[0], 0)

    def test_playlist_order_is_preserved_across_libraries(self):
        playlist = self.manager.create_playlist("Ordered")
        self.manager.add_tracks_to_playlist(playlist["uid"], [
            _track(self.lib_a / "1.mp3", track_no="1"),
            _track(self.lib_b / "2.mp3", track_no="2"),
        ])
        tracks = self.manager.get_playlist_tracks(playlist["uid"])
        self.assertEqual([t["file_path"] for t in tracks],
                         [str(self.lib_a / "1.mp3"), str(self.lib_b / "2.mp3")])


class TestUnsortedImport(unittest.TestCase):
    def test_import_continues_numbering_and_uses_unsorted_folder(self):
        tmp = Path(tempfile.mkdtemp(prefix="malka_unsorted_"))
        lib = tmp / "lib"
        lib.mkdir()
        src = tmp / "src"
        src.mkdir()
        create_dummy_mp3(src / "loose one.mp3")
        create_dummy_mp3(src / "loose two.mp3")

        scratch = sqlite3.connect(":memory:")
        scratch.row_factory = sqlite3.Row
        init_schema(scratch)
        analysis = analyze_import_folder(str(src), scratch)
        self.assertEqual(len(analysis.tracks), 2)

        dlg = ImportDialog(analysis, unsorted=True, next_track_no=4)
        self.assertEqual(dlg.album_edit.text(), UNSORTED_ALBUM)
        self.assertEqual(dlg.album_artist_edit.text(), UNSORTED_ARTIST)
        self.assertFalse(dlg.album_edit.isEnabled())
        self.assertFalse(dlg.album_artist_edit.isEnabled())

        album, tracks = dlg.get_result_data()
        self.assertTrue(album["is_unsorted"])
        self.assertEqual([t["track_no"] for t in tracks], ["4", "5"])
        self.assertEqual([t["year"] for t in tracks], ["", ""])
        self.assertEqual([t["disc_no"] for t in tracks], ["1", "1"])
        self.assertEqual([t["title"] for t in tracks], ["loose one", "loose two"])

        db_file = lib / ".malka" / "library.db"
        init_db(str(db_file))
        conn = get_connection(str(db_file))
        try:
            ok, msg, paths = execute_import(
                analysis, album, tracks, str(lib), "<track_no>. <title>", conn
            )
        finally:
            conn.close()
        self.assertTrue(ok, msg)
        self.assertEqual(len(paths), 2)
        files = sorted((lib / UNSORTED_FOLDER).glob("*.mp3"))
        self.assertEqual([f.name for f in files], ["04. loose one.mp3", "05. loose two.mp3"])
        tags = read_tags(str(files[0]))
        self.assertEqual(tags["album"], UNSORTED_ALBUM)
        self.assertEqual(tags["album_artist"], UNSORTED_ARTIST)
        self.assertEqual(tags["track_no"], "04")


class TestImportModeDialog(unittest.TestCase):
    def test_unsorted_card_selects_mode(self):
        dlg = ImportModeDialog("Some folder")
        dlg.unsorted_card.clicked.emit(MODE_UNSORTED)
        self.assertEqual(dlg.chosen_mode, MODE_UNSORTED)

    def test_album_card_selects_mode(self):
        dlg = ImportModeDialog("Some folder")
        dlg.album_card.clicked.emit("album")
        self.assertEqual(dlg.chosen_mode, "album")


class TestReadOnlyLibrary(unittest.TestCase):
    def test_read_only_library_is_unavailable_without_fallback(self):
        tmp = Path(tempfile.mkdtemp(prefix="malka_ro_"))
        lib = tmp / "network"
        lib.mkdir()
        (lib / "Artist").mkdir()
        try:
            lib.chmod(0o500)
            config.set_library_paths([str(lib)])
            manager = LibraryManager()
            entry = manager.libraries[0]
            self.assertFalse(entry.available)
            self.assertIsNone(entry.conn)
            self.assertEqual(entry.db_path, lib / ".malka" / "library.db")
            self.assertFalse((tmp / "appdata").exists())
            manager.close()
        finally:
            lib.chmod(0o700)
            config.set_library_paths([])


class TestSelectingMalkaFolder(unittest.TestCase):
    def setUp(self):
        from tests.test_core import create_dummy_mp3
        from malka.tags import write_tags
        self.tmp = Path(tempfile.mkdtemp(prefix="malka_select_dotmalka_"))
        self.lib = self.tmp / "lib"
        (self.lib / ".malka").mkdir(parents=True)
        album = self.lib / "Artist" / "2020 - Album"
        album.mkdir(parents=True)
        audio = album / "01. Song.mp3"
        create_dummy_mp3(audio)
        write_tags(str(audio), title="Song", artist="Artist",
                   album_artist="Artist", album="Album", year="2020",
                   genre="Rock", track_no="1")
        config.set_library_paths([])

    def tearDown(self):
        config.set_library_paths([])

    def test_dot_malka_selection_is_normalized_to_library_root(self):
        self.assertTrue(config.add_library_path(str(self.lib / ".malka")))
        self.assertEqual(config.library_paths, [str(self.lib)])

    def test_selected_dot_malka_existing_db_is_used_without_scan(self):
        from malka.scanner import LibraryScanner
        from malka.ui.main_window import MainWindow
        from PyQt6.QtWidgets import QApplication

        app = QApplication.instance() or QApplication([])
        db = self.lib / ".malka" / "library.db"
        from malka.db import init_db
        init_db(str(db))
        LibraryScanner(str(self.lib), str(db), force_rescan=True).run()
        config.set_library_paths([str(self.lib / ".malka")])
        win = MainWindow(check_first_launch=False)
        try:
            win.refresh_library_view()
            for _ in range(20):
                app.processEvents()
            albums = [a for a in win.all_albums_cache if not a.get("is_unsorted")]
            self.assertEqual([a["album"] for a in albums], ["Album"])
            self.assertTrue(win.scanner_thread is None or not win.scanner_thread.isRunning())
        finally:
            win.close()
