"""Per-library databases and the aggregate read connection used by the UI.

Every configured library folder owns an independent SQLite database in
``<library>/.malka/library.db``.  The UI keeps using the familiar ``db.py``
query helpers by reading from one in-memory connection that ATTACHes all
library databases and exposes ``tracks``/``artists`` as UNION views.  Writes
are routed to the owning library through the helpers below.
"""
import hashlib
import os
import shutil
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from malka.config import APP_DIR, config
from malka.db import (
    delete_tracks_by_paths as _delete_tracks_by_paths,
    get_connection,
    init_db,
    init_schema,
    set_artist_image as _set_artist_image,
    update_track_by_path,
    upsert_track as _upsert_track,
)

UNSORTED_ALBUM = "Unsorted tracks"
UNSORTED_ARTIST = "Various Artists"
UNSORTED_FOLDER = "Various Artists/Unknown - Unsorted tracks"
LIBRARY_DIR = ".malka"


def _norm_path(path: str) -> str:
    try:
        return os.path.normcase(os.path.abspath(os.path.expanduser(str(path))))
    except Exception:
        return str(path)


@dataclass
class Library:
    root: str
    db_path: Path
    conn: Optional[sqlite3.Connection] = None
    available: bool = False
    # False when .malka could not be created in the library (read-only share)
    # and the database lives in the app data folder instead.
    portable: bool = True

    @property
    def unsorted_dir(self) -> Path:
        return Path(self.root) / UNSORTED_FOLDER


class LibraryManager:
    def __init__(self):
        self.libraries: List[Library] = []
        self.read_conn = sqlite3.connect(":memory:", check_same_thread=False)
        self.read_conn.row_factory = sqlite3.Row
        self._view_mode = False
        self.reload()

    # ------------------------------------------------------------------
    # Setup
    # ------------------------------------------------------------------
    def reload(self) -> None:
        """(Re)opens every configured library and rebuilds the aggregate views."""
        for lib in self.libraries:
            if lib.conn is not None:
                try:
                    lib.conn.close()
                except Exception:
                    pass

        libraries: List[Library] = []
        for root in config.library_paths:
            db_path = Path(root) / LIBRARY_DIR / "library.db"
            lib = Library(root=root, db_path=db_path)
            if not Path(root).is_dir():
                libraries.append(lib)
                continue
            try:
                db_path.parent.mkdir(parents=True, exist_ok=True)
                init_db(str(db_path))
                lib.conn = get_connection(str(db_path))
                lib.available = True
                try:
                    # The shop for loose singles: always exists in every writable library.
                    Path(root, UNSORTED_FOLDER).mkdir(parents=True, exist_ok=True)
                except Exception:
                    lib.portable = False
            except Exception:
                # Read-only library (common for network shares): keep the
                # library usable and store its database in the app folder.
                lib.portable = False
                try:
                    fallback = self._fallback_db_path(root)
                    fallback.parent.mkdir(parents=True, exist_ok=True)
                    init_db(str(fallback))
                    lib.db_path = fallback
                    lib.conn = get_connection(str(fallback))
                    lib.available = True
                except Exception:
                    lib.conn = None
                    lib.available = False
            libraries.append(lib)

        self.libraries = libraries
        self._migrate_legacy_database()
        self._migrate_unsorted_folder()
        self._migrate_assets()
        self._rebuild_views()

    @staticmethod
    def _fallback_db_path(root: str) -> Path:
        digest = hashlib.sha1(_norm_path(root).encode("utf-8")).hexdigest()[:16]
        return APP_DIR / "libraries" / f"{digest}.db"

    def _migrate_unsorted_folder(self) -> None:
        """Older libraries kept Unsorted tracks at the library root."""
        for lib in self.active_libraries():
            new_dir = Path(lib.root) / UNSORTED_FOLDER
            old_dirs = [
                Path(lib.root) / "Unsorted tracks",
                Path(lib.root) / "Various Artists" / "Unsorted tracks",
            ]
            entries = []
            for old_dir in old_dirs:
                if not old_dir.is_dir():
                    continue
                try:
                    entries.extend([p for p in old_dir.iterdir() if p.is_file()])
                except Exception:
                    continue
            if not entries:
                continue
            try:
                new_dir.mkdir(parents=True, exist_ok=True)
            except Exception:
                continue
            moved = []
            for source in entries:
                dest = new_dir / source.name
                counter = 1
                while dest.exists():
                    dest = new_dir / f"{source.stem} ({counter}){source.suffix}"
                    counter += 1
                try:
                    shutil.move(str(source), str(dest))
                    moved.append((str(source), str(dest)))
                except Exception:
                    continue
            for old_path, new_path in moved:
                for target in self.active_libraries():
                    try:
                        target.conn.execute(
                            "UPDATE tracks SET file_path = ? WHERE file_path = ?",
                            (new_path, old_path),
                        )
                        target.conn.execute(
                            "UPDATE playlist_tracks SET file_path = ? WHERE file_path = ?",
                            (new_path, old_path),
                        )
                        target.conn.commit()
                    except Exception:
                        pass
            for old_dir in old_dirs:
                try:
                    old_dir.rmdir()
                except Exception:
                    pass

    @staticmethod
    def _move_asset(path_str: str, target_dir: Path) -> Optional[str]:
        """Copies an asset into the library .malka folder and returns the new path."""
        if not path_str:
            return None
        source = Path(path_str)
        if not source.is_file():
            return None
        try:
            if target_dir.resolve() in source.resolve().parents:
                return str(source)
            target_dir.mkdir(parents=True, exist_ok=True)
            dest = target_dir / source.name
            if not dest.exists():
                shutil.copy2(source, dest)
            return str(dest)
        except Exception:
            return None

    def _migrate_assets(self) -> None:
        """Moves covers, artist photos and playlist covers into each library's .malka."""
        copied_sources = []
        for lib in self.active_libraries():
            # Artwork belongs to the library, not to the fallback database in
            # the app folder used for non-portable network shares.
            data_dir = Path(lib.root) / ".malka"
            try:
                data_dir.mkdir(parents=True, exist_ok=True)
            except Exception:
                data_dir = lib.db_path.parent
            marker = data_dir / ".assets_2_0_migrated"
            if marker.exists():
                continue
            data_prefix = _norm_path(data_dir) + os.sep
            try:
                covers = lib.conn.execute(
                    "SELECT id, cover_cache_path FROM tracks "
                    "WHERE has_cover = 1 AND cover_cache_path IS NOT NULL "
                    "AND cover_cache_path != ''"
                ).fetchall()
                for row in covers:
                    if _norm_path(row["cover_cache_path"]).startswith(data_prefix):
                        continue
                    new_path = self._move_asset(row["cover_cache_path"], data_dir / "covers")
                    if new_path and new_path != row["cover_cache_path"]:
                        copied_sources.append(row["cover_cache_path"])
                        lib.conn.execute(
                            "UPDATE tracks SET cover_cache_path = ? WHERE id = ?",
                            (new_path, row["id"]),
                        )
                artists = lib.conn.execute("SELECT name, image_path FROM artists").fetchall()
                for row in artists:
                    if _norm_path(row["image_path"]).startswith(data_prefix):
                        continue
                    new_path = self._move_asset(row["image_path"], data_dir / "artists")
                    if new_path and new_path != row["image_path"]:
                        copied_sources.append(row["image_path"])
                        lib.conn.execute(
                            "UPDATE artists SET image_path = ? WHERE name = ?",
                            (new_path, row["name"]),
                        )
                playlists = lib.conn.execute(
                    "SELECT uid, cover_path FROM playlists WHERE cover_path != ''"
                ).fetchall()
                for row in playlists:
                    if _norm_path(row["cover_path"]).startswith(data_prefix):
                        continue
                    new_path = self._move_asset(row["cover_path"], data_dir / "playlists")
                    if new_path and new_path != row["cover_path"]:
                        copied_sources.append(row["cover_path"])
                        lib.conn.execute(
                            "UPDATE playlists SET cover_path = ? WHERE uid = ?",
                            (new_path, row["uid"]),
                        )
                lib.conn.commit()
                try:
                    marker.write_text("2.0", encoding="utf-8")
                except Exception:
                    pass
            except Exception:
                pass

        # Remove migrated files from the application folder once every active
        # library has its own copy (the app folder should only hold config).
        if copied_sources:
            referenced = set()
            for lib in self.active_libraries():
                try:
                    for row in lib.conn.execute(
                        "SELECT cover_cache_path FROM tracks WHERE cover_cache_path != ''"
                    ):
                        referenced.add(_norm_path(row["cover_cache_path"]))
                    for row in lib.conn.execute(
                        "SELECT image_path FROM artists WHERE image_path != ''"
                    ):
                        referenced.add(_norm_path(row["image_path"]))
                    for row in lib.conn.execute(
                        "SELECT cover_path FROM playlists WHERE cover_path != ''"
                    ):
                        referenced.add(_norm_path(row["cover_path"]))
                except Exception:
                    continue
            for source in copied_sources:
                try:
                    source_path = Path(source)
                    if source_path.is_file() and _norm_path(source) not in referenced:
                        source_path.unlink()
                except Exception:
                    pass

    def _table_columns(self, conn: sqlite3.Connection, table: str) -> List[str]:
        rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
        return [row["name"] for row in rows]

    def _rebuild_views(self) -> None:
        conn = self.read_conn
        # Never touch the library databases here: an unqualified DROP could
        # resolve to an attached database and delete its real tables.
        for name in ("tracks", "artists"):
            try:
                conn.execute(f"DROP VIEW IF EXISTS temp.{name}")
            except sqlite3.DatabaseError:
                pass
            try:
                conn.execute(f"DROP TABLE IF EXISTS main.{name}")
            except sqlite3.DatabaseError:
                pass

        for row in conn.execute("PRAGMA database_list").fetchall():
            name = row["name"]
            if name not in ("main", "temp"):
                try:
                    conn.execute(f"DETACH DATABASE {name}")
                except sqlite3.DatabaseError:
                    pass

        active = [lib for lib in self.libraries if lib.conn is not None]
        if not active:
            init_schema(conn)
            conn.commit()
            self._view_mode = False
            return

        for index, lib in enumerate(active):
            conn.execute(f"ATTACH DATABASE ? AS lib{index}", (str(lib.db_path),))

        tracks_cols = ", ".join(f'"{c}"' for c in self._table_columns(active[0].conn, "tracks"))
        artists_cols = ", ".join(f'"{c}"' for c in self._table_columns(active[0].conn, "artists"))
        tracks_sql = " UNION ALL ".join(
            f"SELECT {tracks_cols} FROM lib{i}.tracks" for i in range(len(active))
        )
        artists_sql = " UNION ALL ".join(
            f"SELECT {artists_cols} FROM lib{i}.artists" for i in range(len(active))
        )
        conn.execute(f"CREATE TEMP VIEW tracks AS {tracks_sql}")
        conn.execute(f"CREATE TEMP VIEW artists AS {artists_sql}")
        conn.commit()
        self._view_mode = True

    def _migrate_legacy_database(self) -> None:
        """One-time import of the single app-folder database used by Malka 1.x."""
        legacy = APP_DIR / "library.db"
        marker = APP_DIR / ".library_v2_migrated"
        if not legacy.exists() or marker.exists():
            return
        active = [lib for lib in self.libraries if lib.conn is not None]
        if not active:
            return
        try:
            old = sqlite3.connect(str(legacy))
            old.row_factory = sqlite3.Row
            for row in old.execute("SELECT * FROM tracks").fetchall():
                lib = self.library_for_path(row["file_path"])
                if lib is not None and lib.conn is not None:
                    _upsert_track(lib.conn, dict(row))
            artists = old.execute("SELECT name, image_path FROM artists").fetchall()
            for lib in active:
                for artist in artists:
                    if artist["image_path"]:
                        _set_artist_image(lib.conn, artist["name"], artist["image_path"])
                lib.conn.commit()
            old.close()
            marker.write_text("2.0", encoding="utf-8")
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Routing
    # ------------------------------------------------------------------
    def active_libraries(self) -> List[Library]:
        return [lib for lib in self.libraries if lib.conn is not None]

    def primary_conn(self) -> Optional[sqlite3.Connection]:
        active = self.active_libraries()
        return active[0].conn if active else None

    def library_for_root(self, root: str) -> Optional[Library]:
        key = _norm_path(root)
        for lib in self.libraries:
            if _norm_path(lib.root) == key:
                return lib
        return None

    def library_for_path(self, file_path: str) -> Optional[Library]:
        if not file_path:
            return None
        target = _norm_path(file_path)
        best: Optional[Library] = None
        best_len = -1
        for lib in self.libraries:
            if lib.conn is None:
                continue
            root = _norm_path(lib.root)
            if target == root or target.startswith(root + os.sep):
                if len(root) > best_len:
                    best = lib
                    best_len = len(root)
        return best

    def conn_for_path(self, file_path: str) -> Optional[sqlite3.Connection]:
        lib = self.library_for_path(file_path)
        return lib.conn if lib else self.primary_conn()

    def conn_for_root(self, root: str) -> Optional[sqlite3.Connection]:
        lib = self.library_for_root(root)
        return lib.conn if lib else self.primary_conn()

    def commit_all(self) -> None:
        for lib in self.active_libraries():
            try:
                lib.conn.commit()
            except Exception:
                pass

    def close(self) -> None:
        for lib in self.libraries:
            if lib.conn is not None:
                try:
                    lib.conn.close()
                except Exception:
                    pass
        try:
            self.read_conn.close()
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Writes
    # ------------------------------------------------------------------
    def upsert_track(self, track: Dict[str, Any]) -> None:
        conn = self.conn_for_path(track.get("file_path", ""))
        if conn is None:
            return
        _upsert_track(conn, track)

    def update_track(self, track: Dict[str, Any], data: Dict[str, Any]) -> None:
        """Updates a track addressed by file path (ids are only unique per library)."""
        conn = self.conn_for_path(track.get("file_path", ""))
        if conn is None:
            return
        update_track_by_path(conn, track.get("file_path", ""), data)

    def update_track_duration(self, file_path: str, duration: float) -> None:
        from malka.db import update_track_duration

        conn = self.conn_for_path(file_path)
        if conn is not None:
            update_track_duration(conn, file_path, duration)

    def delete_tracks_by_paths(self, paths: Iterable[str]) -> int:
        grouped: Dict[int, List[str]] = {}
        conns: Dict[int, sqlite3.Connection] = {}
        for path in paths:
            conn = self.conn_for_path(path)
            if conn is None:
                continue
            grouped.setdefault(id(conn), []).append(path)
            conns[id(conn)] = conn
        removed = 0
        for key, chunk in grouped.items():
            removed += _delete_tracks_by_paths(conns[key], chunk)
        return removed

    def delete_tracks_under_root(self, root: str) -> int:
        from malka.db import delete_tracks_under_root

        conn = self.conn_for_root(root)
        if conn is None:
            return 0
        return delete_tracks_under_root(conn, root)

    def set_artist_image(self, artist_name: str, image_path: Optional[str]) -> None:
        for lib in self.active_libraries():
            try:
                local_path = None
                if image_path and Path(image_path).is_file():
                    target_dir = lib.db_path.parent / "artists"
                    target_dir.mkdir(parents=True, exist_ok=True)
                    dest = target_dir / Path(image_path).name
                    if Path(image_path).resolve() != dest.resolve():
                        shutil.copy2(image_path, dest)
                    local_path = str(dest)
                _set_artist_image(lib.conn, artist_name, local_path)
                lib.conn.commit()
            except Exception:
                pass

    def get_artist_image(self, artist_name: str) -> Optional[str]:
        for lib in self.active_libraries():
            try:
                row = lib.conn.execute(
                    "SELECT image_path FROM artists WHERE name = ? AND image_path != ''",
                    (artist_name,),
                ).fetchone()
                if row and row["image_path"]:
                    return row["image_path"]
            except Exception:
                continue
        return None

    def has_missing_cover_files(self, sample: int = 100) -> bool:
        """True when cached artwork files referenced by the DB are gone."""
        checked = 0
        for lib in self.active_libraries():
            try:
                rows = lib.conn.execute(
                    "SELECT cover_cache_path FROM tracks "
                    "WHERE has_cover = 1 AND cover_cache_path IS NOT NULL "
                    "AND cover_cache_path != '' LIMIT ?",
                    (max(1, sample),),
                ).fetchall()
            except Exception:
                continue
            for row in rows:
                checked += 1
                if not Path(row["cover_cache_path"]).exists():
                    return True
                if checked >= sample:
                    return False
        return False

    def refresh_organization_flags(self, template: Optional[str] = None) -> None:
        from malka.organizer import refresh_organization_flags

        template = template or getattr(config, "track_naming_format", "<track_no>. <title>")
        for lib in self.active_libraries():
            try:
                refresh_organization_flags(lib.conn, [lib.root], template)
            except Exception:
                pass

    def with_unsorted_album(self, albums: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Adds the always-present "Unsorted tracks" album of every library."""
        if not self.active_libraries():
            return albums
        for album in albums:
            if album.get("album") == UNSORTED_ALBUM and album.get("album_artist") == UNSORTED_ARTIST:
                album["is_unsorted"] = True
                album["display_artist"] = UNSORTED_ARTIST
                album["is_compilation"] = True
                return albums
        albums.append({
            "album": UNSORTED_ALBUM,
            "album_artist": UNSORTED_ARTIST,
            "display_artist": UNSORTED_ARTIST,
            "year": "",
            "track_count": 0,
            "cover_path": "",
            "disc_count": 1,
            "is_compilation": True,
            "has_bad_encoding": False,
            "is_organized": True,
            "is_unsorted": True,
        })
        return albums

    # ------------------------------------------------------------------
    # Playlists (duplicated into every library database)
    # ------------------------------------------------------------------
    def get_playlists(self) -> List[Dict[str, Any]]:
        seen: Dict[str, Dict[str, Any]] = {}
        for lib in self.active_libraries():
            try:
                rows = lib.conn.execute("SELECT * FROM playlists").fetchall()
                for row in rows:
                    uid = row["uid"]
                    if uid in seen:
                        continue
                    item = dict(row)
                    item["track_count"] = lib.conn.execute(
                        "SELECT COUNT(*) FROM playlist_tracks WHERE playlist_uid = ?", (uid,)
                    ).fetchone()[0]
                    seen[uid] = item
            except Exception:
                continue
        return sorted(seen.values(), key=lambda p: (p.get("created_at") or 0, p["name"].lower()))

    def get_playlist(self, uid: str) -> Optional[Dict[str, Any]]:
        for playlist in self.get_playlists():
            if playlist["uid"] == uid:
                return playlist
        return None

    def get_playlist_tracks(self, uid: str) -> List[Dict[str, Any]]:
        for lib in self.active_libraries():
            try:
                rows = lib.conn.execute(
                    "SELECT * FROM playlist_tracks WHERE playlist_uid = ? ORDER BY position",
                    (uid,),
                ).fetchall()
                if rows:
                    result = []
                    for row in rows:
                        track = dict(row)
                        # Enrich with the live library entry so the playlist page
                        # shows duration, artwork and comments like an album.
                        try:
                            live = lib.conn.execute(
                                "SELECT duration, cover_cache_path, comment, album, "
                                "artist, title, track_no, disc_no FROM tracks "
                                "WHERE file_path = ? LIMIT 1",
                                (track.get("file_path", ""),),
                            ).fetchone()
                        except Exception:
                            live = None
                        if live:
                            for key in ("duration", "cover_cache_path", "comment",
                                        "album", "artist", "title", "track_no", "disc_no"):
                                if not track.get(key) and live[key]:
                                    track[key] = live[key]
                        result.append(track)
                    return result
            except Exception:
                continue
        return []

    def create_playlist(self, name: str, cover_path: str = "") -> Optional[Dict[str, Any]]:
        import time
        import uuid

        name = (name or "").strip()
        if not name:
            return None
        uid = uuid.uuid4().hex
        created = time.time()
        for lib in self.active_libraries():
            try:
                lib.conn.execute(
                    "INSERT INTO playlists (uid, name, cover_path, created_at) VALUES (?, ?, ?, ?)",
                    (uid, name, cover_path or "", created),
                )
                lib.conn.commit()
            except Exception:
                pass
        return {"uid": uid, "name": name, "cover_path": cover_path or "", "created_at": created, "track_count": 0}

    def delete_playlist(self, uid: str) -> None:
        for lib in self.active_libraries():
            try:
                lib.conn.execute("DELETE FROM playlists WHERE uid = ?", (uid,))
                lib.conn.execute("DELETE FROM playlist_tracks WHERE playlist_uid = ?", (uid,))
                lib.conn.commit()
            except Exception:
                pass

    def rename_playlist(self, uid: str, name: str) -> None:
        for lib in self.active_libraries():
            try:
                lib.conn.execute("UPDATE playlists SET name = ? WHERE uid = ?", (name, uid))
                lib.conn.commit()
            except Exception:
                pass

    def set_playlist_cover(self, uid: str, cover_path: str) -> None:
        for lib in self.active_libraries():
            try:
                local_path = None
                if cover_path and Path(cover_path).is_file():
                    target_dir = lib.db_path.parent / "playlists"
                    target_dir.mkdir(parents=True, exist_ok=True)
                    dest = target_dir / Path(cover_path).name
                    if Path(cover_path).resolve() != dest.resolve():
                        shutil.copy2(cover_path, dest)
                    local_path = str(dest)
                lib.conn.execute(
                    "UPDATE playlists SET cover_path = ? WHERE uid = ?",
                    (local_path or "", uid),
                )
                lib.conn.commit()
            except Exception:
                pass

    def add_tracks_to_playlist(self, uid: str, tracks: Iterable[Dict[str, Any]]) -> int:
        existing = self.get_playlist_tracks(uid)
        position = max((t["position"] for t in existing), default=-1) + 1
        added = 0
        for track in tracks:
            entry = {
                "playlist_uid": uid,
                "position": position,
                "file_path": track.get("file_path", ""),
                "title": track.get("title", ""),
                "artist": track.get("artist", ""),
                "album": track.get("album", ""),
                "duration": float(track.get("duration") or 0.0),
            }
            if not entry["file_path"]:
                continue
            for lib in self.active_libraries():
                try:
                    lib.conn.execute(
                        "INSERT OR REPLACE INTO playlist_tracks "
                        "(playlist_uid, position, file_path, title, artist, album, duration) "
                        "VALUES (:playlist_uid, :position, :file_path, :title, :artist, :album, :duration)",
                        entry,
                    )
                    lib.conn.commit()
                except Exception:
                    pass
            position += 1
            added += 1
        return added

    def remove_playlist_track(self, uid: str, position: int) -> None:
        for lib in self.active_libraries():
            try:
                lib.conn.execute(
                    "DELETE FROM playlist_tracks WHERE playlist_uid = ? AND position = ?", (uid, position)
                )
                lib.conn.commit()
            except Exception:
                pass
        self._compact_playlist(uid)

    def _compact_playlist(self, uid: str) -> None:
        entries = self.get_playlist_tracks(uid)
        for lib in self.active_libraries():
            try:
                lib.conn.execute("DELETE FROM playlist_tracks WHERE playlist_uid = ?", (uid,))
                for index, entry in enumerate(entries):
                    lib.conn.execute(
                        "INSERT INTO playlist_tracks "
                        "(playlist_uid, position, file_path, title, artist, album, duration) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (uid, index, entry["file_path"], entry["title"], entry["artist"],
                         entry["album"], entry["duration"]),
                    )
                lib.conn.commit()
            except Exception:
                pass
