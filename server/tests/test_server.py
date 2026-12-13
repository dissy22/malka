import sqlite3
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from malka_server.app import create_app
from malka_server.catalog import Catalog, decode_album_id


def make_library(tmp: Path) -> Path:
    lib = tmp / "lib"
    data = lib / ".malka"
    covers = data / "covers"
    covers.mkdir(parents=True)
    cover = covers / "cover.jpg"
    cover.write_bytes(b"\xff\xd8\xff\xe0fake-jpeg")
    cover_b = covers / "cover_b.jpg"
    cover_b.write_bytes(b"\xff\xd8\xff\xe0second-cover")

    audio_a = lib / "Artist" / "2020 - Album" / "01. One.mp3"
    audio_b = lib / "Artist" / "2020 - Album" / "02. Two.flac"
    audio_c = lib / "Various Artists" / "Unknown - Unsorted tracks" / "01. Loose.mp3"
    for path, data_bytes in (
        (audio_a, b"a" * 4000),
        (audio_b, b"b" * 8000),
        (audio_c, b"c" * 1200),
    ):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data_bytes)
    video_a = audio_a.with_name(audio_a.stem + "-vid.mp4")
    video_a.write_bytes(b"v" * 3000)

    db = data / "library.db"
    conn = sqlite3.connect(db)
    conn.executescript(
        """
        CREATE TABLE tracks(
            id INTEGER PRIMARY KEY, file_path TEXT, title TEXT, artist TEXT,
            album_artist TEXT, album TEXT, year TEXT, genre TEXT, comment TEXT,
            track_no TEXT, disc_no TEXT, disc_total TEXT, compilation INTEGER,
            has_cover INTEGER, cover_cache_path TEXT, mtime REAL, duration REAL,
            bad_encoding INTEGER, is_organized INTEGER
        );
        CREATE TABLE artists(name TEXT PRIMARY KEY, image_path TEXT);
        CREATE TABLE playlists(
            uid TEXT PRIMARY KEY, name TEXT, cover_path TEXT,
            created_at REAL NOT NULL DEFAULT 0
        );
        CREATE TABLE playlist_tracks(
            playlist_uid TEXT, position INTEGER, file_path TEXT,
            title TEXT, artist TEXT, album TEXT,
            duration REAL NOT NULL DEFAULT 0.0
        );
        """
    )
    rows = [
        (1, str(audio_a), "One", "Artist", "Artist", "Album", "2020", "Rock", "",
         "1", "1", "1", 0, 1, str(cover), 0, 123.0, 0, 1),
        (2, str(audio_b), "Two", "Artist", "Artist", "Album", "2020", "Rock", "",
         "2", "1", "1", 0, 1, str(cover_b), 0, 456.0, 0, 1),
        (3, str(audio_c), "Loose", "Someone", "Various Artists", "Unsorted tracks", "",
         "Pop", "", "1", "1", "1", 1, 1, str(cover), 0, 90.0, 0, 1),
    ]
    conn.executemany("INSERT INTO tracks VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
    conn.execute("INSERT INTO artists VALUES('Artist', ?)", (str(cover),))
    conn.execute(
        "INSERT INTO playlists VALUES('pl-1', 'Mix', ?, 0)", (str(cover),)
    )
    conn.execute(
        "INSERT INTO playlist_tracks VALUES('pl-1', 0, ?, 'One', 'Artist', 'Album', 123.0)",
        (str(audio_a),),
    )
    conn.execute(
        "INSERT INTO playlist_tracks VALUES('pl-1', 1, ?, 'Two', 'Artist', 'Album', 456.0)",
        (str(audio_b),),
    )
    conn.commit()
    conn.close()
    return lib


class ServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="malka_server_test_")
        cls.lib = make_library(Path(cls.tmp.name))
        cls.catalog = Catalog([str(cls.lib)])
        cls.app = create_app(cls.catalog, "secret")
        cls.client = TestClient(cls.app)
        response = cls.client.post(
            "/login", data={"password": "secret"}, follow_redirects=False
        )
        assert response.status_code == 303

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_unauthenticated_api_is_rejected(self):
        fresh = TestClient(self.app)
        self.assertEqual(fresh.get("/api/albums").status_code, 401)

    def test_login_and_index(self):
        fresh = TestClient(self.app)
        self.assertEqual(fresh.get("/", follow_redirects=False).status_code, 303)
        self.assertEqual(fresh.get("/login").status_code, 200)
        response = fresh.post(
            "/login", data={"password": "secret"}, follow_redirects=False
        )
        self.assertEqual(response.status_code, 303)
        self.assertEqual(fresh.get("/").status_code, 200)

    def test_reverse_proxy_prefix(self):
        fresh = TestClient(self.app)
        headers = {"X-Forwarded-Prefix": "/nas-malka"}
        response = fresh.get("/", headers=headers, follow_redirects=False)
        self.assertEqual(response.status_code, 303)
        self.assertEqual(response.headers["location"], "/nas-malka/login")

        response = fresh.get("/login", headers=headers)
        self.assertIn('<base href="/nas-malka/">', response.text)
        self.assertIn('href="static/style.css"', response.text)

        response = fresh.post(
            "/login", data={"password": "secret"}, headers=headers,
            follow_redirects=False,
        )
        self.assertEqual(response.headers["location"], "/nas-malka/")

        response = fresh.get("/", headers=headers)
        self.assertIn('<base href="/nas-malka/">', response.text)
        self.assertIn('src="static/app.js"', response.text)

    def test_wrong_password(self):
        fresh = TestClient(self.app)
        response = fresh.post("/login", data={"password": "nope"})
        self.assertEqual(response.status_code, 401)
        self.assertIn("Неверный пароль", response.text)
        response = fresh.post("/login", data={"password": "неверный"})
        self.assertEqual(response.status_code, 401)

    def test_authenticated_index_contains_dialogs(self):
        response = self.client.get("/")
        self.assertIn('id="dialogOverlay"', response.text)
        self.assertIn('id="nowPlaying"', response.text)
        self.assertIn('src="static/app.js"', response.text)
        self.assertIn('href="static/malka.png"', response.text)

    def test_app_icon_is_served(self):
        response = self.client.get("/static/malka.png")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["content-type"], "image/png")

    def test_browse_tree(self):
        artists = self.client.get("/api/artists").json()["artists"]
        self.assertEqual({a["name"] for a in artists}, {"Artist", "Various Artists"})

        albums = self.client.get("/api/albums").json()["albums"]
        self.assertEqual(albums[0]["album"], "Unsorted tracks")
        self.assertEqual(albums[0]["cover_url"], "static/Music_Icon.svg.webp")
        self.assertEqual(len(albums), 2)
        self.assertEqual(
            self.client.get("/static/Music_Icon.svg.webp").status_code, 200
        )

        genres = self.client.get("/api/genres").json()["genres"]
        self.assertEqual({g["name"] for g in genres}, {"Pop", "Rock"})

        playlists = self.client.get("/api/playlists").json()["playlists"]
        self.assertEqual(playlists[0]["name"], "Mix")
        self.assertEqual(playlists[0]["track_count"], 2)

    def test_album_detail_and_stream(self):
        albums = self.client.get("/api/albums").json()["albums"]
        album = next(a for a in albums if a["album"] == "Album")
        data = self.client.get(f"/api/albums/{album['id']}").json()
        self.assertEqual(len(data["tracks"]), 2)
        self.assertEqual(data["tracks"][0]["title"], "One")
        self.assertNotEqual(
            data["tracks"][0]["cover_url"], data["tracks"][1]["cover_url"]
        )
        first_cover = self.client.get("/" + data["tracks"][0]["cover_url"])
        second_cover = self.client.get("/" + data["tracks"][1]["cover_url"])
        self.assertEqual(first_cover.status_code, 200)
        self.assertEqual(second_cover.status_code, 200)
        self.assertNotEqual(first_cover.content, second_cover.content)

        track = data["tracks"][0]
        response = self.client.get(
            "/" + track["stream_url"], headers={"Range": "bytes=10-19"}
        )
        self.assertEqual(response.status_code, 206)
        self.assertEqual(response.headers["content-range"], "bytes 10-19/4000")
        self.assertEqual(response.content, b"a" * 10)
        self.assertTrue(track.get("video_url"))
        response = self.client.get(
            "/" + track["video_url"], headers={"Range": "bytes=10-19"}
        )
        self.assertEqual(response.status_code, 206)
        self.assertEqual(response.headers["content-type"], "video/mp4")
        self.assertEqual(response.content, b"v" * 10)

    def test_video_is_missing_for_track_without_sibling(self):
        albums = self.client.get("/api/albums").json()["albums"]
        album = next(a for a in albums if a["album"] == "Album")
        tracks = self.client.get(f"/api/albums/{album['id']}").json()["tracks"]
        second = next(t for t in tracks if t["title"] == "Two")
        self.assertIsNone(second["video_url"])

    def test_invalid_range(self):
        track = self.catalog.album(
            next(
                a["id"] for a in self.catalog.albums() if a["album"] == "Album"
            )
        )["tracks"][0]
        response = self.client.get(
            "/" + track["stream_url"], headers={"Range": "bytes=999999-"}
        )
        self.assertEqual(response.status_code, 416)
        self.assertEqual(response.headers["content-range"], "bytes */4000")

    def test_head_stream(self):
        track = self.client.get("/api/albums").json()["albums"]
        album = next(a for a in track if a["album"] == "Album")
        track = self.client.get(f"/api/albums/{album['id']}").json()["tracks"][0]
        response = self.client.head("/" + track["stream_url"])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["content-length"], "4000")
        self.assertEqual(response.content, b"")

    def test_cover_is_served(self):
        album = next(a for a in self.client.get("/api/albums").json()["albums"] if a["album"] == "Album")
        response = self.client.get("/" + album["cover_url"])
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.headers["content-type"].startswith("image/"))

    def test_create_playlist_and_add_track(self):
        album = next(a for a in self.client.get("/api/albums").json()["albums"]
                     if a["album"] == "Album")
        tracks = self.client.get(f"/api/albums/{album['id']}").json()["tracks"]
        created = self.client.post("/api/playlists", json={"name": "From phone"})
        self.assertEqual(created.status_code, 200)
        playlist = created.json()
        self.assertEqual(playlist["name"], "From phone")

        added = self.client.post(
            f"/api/playlists/{playlist['uid']}/tracks",
            json={"track_id": tracks[0]["id"]},
        )
        self.assertEqual(added.status_code, 200)
        data = self.client.get(f"/api/playlists/{playlist['uid']}").json()
        self.assertEqual([t["title"] for t in data["tracks"]], ["One"])

        second = self.client.post(
            f"/api/playlists/{playlist['uid']}/tracks",
            json={"track_id": tracks[1]["id"]},
        )
        self.assertEqual(second.status_code, 200)
        data = self.client.get(f"/api/playlists/{playlist['uid']}").json()
        self.assertEqual([t["title"] for t in data["tracks"]], ["One", "Two"])

    def test_playlist_write_requires_auth(self):
        fresh = TestClient(self.app)
        self.assertEqual(
            fresh.post("/api/playlists", json={"name": "Nope"}).status_code, 401
        )

    def test_playlist_tracks_are_resolved(self):
        playlist = self.client.get("/api/playlists/pl-1").json()
        self.assertEqual([t["title"] for t in playlist["tracks"]], ["One", "Two"])
        self.assertTrue(all(t["stream_url"] for t in playlist["tracks"]))

    def test_artist_and_genre_album_filters(self):
        albums = self.client.get("/api/artists/albums?name=Artist").json()["albums"]
        self.assertEqual([a["album"] for a in albums], ["Album"])
        albums = self.client.get("/api/genres/albums?name=Rock").json()["albums"]
        self.assertEqual([a["album"] for a in albums], ["Album"])

    def test_album_id_roundtrip(self):
        album = self.client.get("/api/albums").json()["albums"][0]
        self.assertEqual(decode_album_id(album["id"]), ("Various Artists", "Unsorted tracks"))


if __name__ == "__main__":
    unittest.main()
