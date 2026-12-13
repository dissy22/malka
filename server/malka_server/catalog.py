"""Access to Malka's per-library SQLite databases.

The desktop application owns the databases.  Catalog reads them through
short-lived ``mode=ro`` connections; the only writes are playlist creation and
adding tracks to playlists, mirrored to every configured library.
"""

from __future__ import annotations

import base64
import json
import os
import sqlite3
import time
import uuid
from contextlib import contextmanager
from urllib.parse import quote
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, Optional, Tuple

NO_DATA = "No data provided"
UNSORTED_ALBUM = "Unsorted tracks"
UNSORTED_ARTIST = "Various Artists"
UNSORTED_COVER_URL = "static/Music_Icon.svg.webp"

AUDIO_EXTENSIONS = {
    ".mp3", ".m4a", ".mp4", ".aac", ".flac", ".ogg", ".oga", ".opus",
    ".wav", ".wave", ".aiff", ".aif", ".wv", ".ape", ".alac",
}

VIDEO_EXTENSIONS = {
    ".mp4", ".mkv", ".webm", ".mov", ".m4v", ".avi", ".flv", ".wmv",
    ".ts", ".mpg", ".mpeg",
}
VIDEO_SUFFIX = "-vid"


def find_video_sibling(audio_path: Any) -> Optional[Path]:
    """Matches the desktop app: <audio stem>-vid.<video ext> next to audio."""
    if not audio_path:
        return None
    path = Path(str(audio_path))
    if not path.stem:
        return None
    for ext in VIDEO_EXTENSIONS:
        for candidate_ext in (ext, ext.upper()):
            candidate = path.with_name(path.stem + VIDEO_SUFFIX + candidate_ext)
            try:
                if candidate.is_file():
                    return candidate
            except OSError:
                continue
    return None


@dataclass(frozen=True)
class Library:
    index: int
    root: Path
    db_path: Path

    @property
    def label(self) -> str:
        return self.root.name or str(self.root)


def _db_path_from_argument(value: str) -> Tuple[Path, Path]:
    """Accepts either a library root or its .malka directory."""
    path = Path(value).expanduser()
    if path.name == ".malka" and (path / "library.db").is_file():
        return path.parent.resolve(), (path / "library.db").resolve()
    if (path / ".malka" / "library.db").is_file():
        return path.resolve(), (path / ".malka" / "library.db").resolve()
    raise ValueError(
        f"Not a Malka library (expected <root>/.malka/library.db): {value}"
    )


def _connect(db_path: Path) -> sqlite3.Connection:
    uri = f"file:{quote(db_path.as_posix(), safe='/')}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=5.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA busy_timeout = 3000")
    except sqlite3.Error:
        pass
    return conn


def _num(value: Any, default: int = 999999) -> int:
    try:
        text = str(value).strip()
        digits = ""
        for ch in text:
            if ch.isdigit():
                digits += ch
            else:
                break
        return int(digits) if digits else default
    except Exception:
        return default


def _key(value: str) -> str:
    return (value or "").strip().casefold()


def _cover_url_for_path(path: Any) -> Optional[str]:
    return str(path) if path else None


def _encode_album_id(album_artist: str, album: str) -> str:
    raw = json.dumps([album_artist, album], ensure_ascii=False).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_album_id(album_id: str) -> Tuple[str, str]:
    padded = album_id + "=" * (-len(album_id) % 4)
    try:
        raw = base64.urlsafe_b64decode(padded.encode("ascii"))
        album_artist, album = json.loads(raw.decode("utf-8"))
    except Exception as exc:
        raise ValueError("Invalid album id") from exc
    if not isinstance(album_artist, str) or not isinstance(album, str):
        raise ValueError("Invalid album id")
    return album_artist, album


class Catalog:
    def __init__(self, library_paths: Iterable[str]):
        libraries: List[Library] = []
        seen = set()
        for value in library_paths:
            root, db_path = _db_path_from_argument(value)
            if db_path in seen:
                continue
            seen.add(db_path)
            libraries.append(Library(len(libraries), root, db_path))
        if not libraries:
            raise ValueError("At least one Malka library is required")
        self.libraries = libraries

    # ------------------------------------------------------------------
    # Filesystem safety
    # ------------------------------------------------------------------
    def is_inside_library(self, path: Path) -> bool:
        try:
            resolved = path.expanduser().resolve()
        except Exception:
            return False
        for lib in self.libraries:
            try:
                resolved.relative_to(lib.root)
                return True
            except ValueError:
                continue
        return False

    def safe_file(self, value: Any) -> Optional[Path]:
        if not value:
            return None
        try:
            path = Path(str(value)).expanduser()
        except Exception:
            return None
        if not path.is_file():
            return None
        if not self.is_inside_library(path):
            return None
        return path

    def cover_for_album_key(self, album_artist: str, album: str) -> Optional[Path]:
        for lib in self.libraries:
            try:
                with self._connect(lib) as conn:
                    row = conn.execute(
                        "SELECT cover_cache_path FROM tracks "
                        "WHERE album = ? AND album_artist = ? AND has_cover = 1 "
                        "AND cover_cache_path IS NOT NULL AND cover_cache_path != '' "
                        "LIMIT 1",
                        (album, album_artist),
                    ).fetchone()
            except sqlite3.Error:
                continue
            path = self.safe_file(row["cover_cache_path"]) if row else None
            if path:
                return path
        return None

    @contextmanager
    def _connect(self, lib: Library) -> Iterator[sqlite3.Connection]:
        conn = _connect(lib.db_path)
        try:
            yield conn
        finally:
            conn.close()

    @contextmanager
    def _connect_write(self, lib: Library) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(lib.db_path), timeout=5.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA busy_timeout = 3000")
            conn.execute("PRAGMA journal_mode = WAL")
        except sqlite3.DatabaseError:
            pass
        try:
            yield conn
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Albums
    # ------------------------------------------------------------------
    def albums(
        self,
        artist: Optional[str] = None,
        genre: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        merged: Dict[Tuple[str, str], Dict[str, Any]] = {}
        for lib in self.libraries:
            where = []
            params: List[Any] = []
            if genre:
                where.append("LOWER(genre) = LOWER(?)")
                params.append(genre)
            query = (
                "SELECT album, album_artist, COUNT(*) AS track_count, "
                "MIN(CASE WHEN year NOT IN ('', ?) THEN year END) AS year, "
                "MAX(compilation) AS compilation, "
                "MAX(CASE WHEN has_cover = 1 THEN cover_cache_path END) AS cover_path, "
                "COUNT(DISTINCT disc_no) AS disc_count, "
                "MAX(CASE WHEN year != '' THEN year END) AS any_year "
                "FROM tracks "
            )
            if where:
                query += "WHERE " + " AND ".join(where) + " "
            query += "GROUP BY album, album_artist"
            try:
                with self._connect(lib) as conn:
                    rows = conn.execute(query, (NO_DATA, *params)).fetchall()
            except sqlite3.Error:
                continue
            for row in rows:
                album = row["album"] or ""
                album_artist = row["album_artist"] or ""
                if not album and not album_artist:
                    continue
                key = (_key(album_artist), _key(album))
                item = merged.get(key)
                cover = self.safe_file(row["cover_path"])
                if item is None:
                    item = {
                        "album": album,
                        "album_artist": album_artist,
                        "display_artist": album_artist or "Unknown Artist",
                        "year": (row["year"] or "").strip(),
                        "track_count": int(row["track_count"] or 0),
                        "disc_count": int(row["disc_count"] or 1),
                        "is_compilation": bool(row["compilation"]),
                        "cover_path": str(cover) if cover else "",
                    }
                    merged[key] = item
                else:
                    item["track_count"] += int(row["track_count"] or 0)
                    if not item["year"] and row["year"]:
                        item["year"] = row["year"].strip()
                    if not item["cover_path"] and cover:
                        item["cover_path"] = str(cover)

        result = list(merged.values())
        if artist:
            target = _key(artist)
            result = [
                a for a in result
                if _key(a["album_artist"]) == target
                or _key(a["display_artist"]) == target
            ]

        def sort_key(a: Dict[str, Any]):
            is_unsorted = (
                a["album"] == UNSORTED_ALBUM
                and a["album_artist"] == UNSORTED_ARTIST
            )
            return (
                0 if is_unsorted else 1,
                _key(a["display_artist"]),
                _num(a["year"]),
                _key(a["album"]),
            )

        result.sort(key=sort_key)
        for album in result:
            album["id"] = _encode_album_id(
                album["album_artist"], album["album"]
            )
            if (
                album["album"] == UNSORTED_ALBUM
                and album["album_artist"] == UNSORTED_ARTIST
            ):
                album["is_unsorted"] = True
                album["cover_url"] = UNSORTED_COVER_URL
            else:
                album["cover_url"] = (
                    f"api/albums/{album['id']}/cover"
                    if album["cover_path"] else None
                )
        return result

    def album(self, album_id: str) -> Dict[str, Any]:
        album_artist, album_name = decode_album_id(album_id)
        tracks: List[Dict[str, Any]] = []
        seen_paths = set()
        cover_path: Optional[Path] = None
        year = ""
        for lib in self.libraries:
            try:
                with self._connect(lib) as conn:
                    rows = conn.execute(
                        "SELECT * FROM tracks WHERE album = ? AND album_artist = ? "
                        "ORDER BY "
                        "CASE WHEN disc_no GLOB '[0-9]*' THEN CAST(disc_no AS INTEGER) ELSE 1 END, "
                        "CASE WHEN track_no GLOB '[0-9]*' THEN CAST(track_no AS INTEGER) ELSE 999999 END, "
                        "track_no, title",
                        (album_name, album_artist),
                    ).fetchall()
            except sqlite3.Error:
                continue
            for row in rows:
                path = row["file_path"]
                if not path or path in seen_paths:
                    continue
                seen_paths.add(path)
                if not year and row["year"] and row["year"] != NO_DATA:
                    year = row["year"]
                if cover_path is None:
                    cover_path = self.safe_file(row["cover_cache_path"]) if row["has_cover"] else None
                tracks.append(self._track_json(row, lib))

        if not tracks:
            raise KeyError("Album not found")
        tracks.sort(key=lambda t: (
            _num(t.get("disc_no"), 1),
            _num(t.get("track_no"), 999999),
            _key(t.get("title", "")),
        ))
        album = {
            "id": album_id,
            "album": album_name,
            "album_artist": album_artist,
            "display_artist": album_artist or "Unknown Artist",
            "year": year,
            "track_count": len(tracks),
            "cover_path": str(cover_path) if cover_path else "",
            "tracks": tracks,
        }
        if (
            album_name == UNSORTED_ALBUM
            and album_artist == UNSORTED_ARTIST
        ):
            album["is_unsorted"] = True
            album["cover_url"] = UNSORTED_COVER_URL
        else:
            album["cover_url"] = (
                f"api/albums/{album_id}/cover" if cover_path else None
            )
        return album

    # ------------------------------------------------------------------
    # Artists
    # ------------------------------------------------------------------
    def artists(self) -> List[Dict[str, Any]]:
        merged: Dict[str, Dict[str, Any]] = {}
        for lib in self.libraries:
            try:
                with self._connect(lib) as conn:
                    rows = conn.execute(
                        "SELECT CASE "
                        "  WHEN album_artist NOT IN ('', ?) THEN album_artist "
                        "  ELSE artist END AS name, "
                        "COUNT(DISTINCT album) AS album_count, "
                        "COUNT(*) AS track_count, "
                        "MAX(CASE WHEN has_cover = 1 THEN cover_cache_path END) AS sample_cover "
                        "FROM tracks "
                        "WHERE (album_artist NOT IN ('', ?) OR artist NOT IN ('', ?)) "
                        "GROUP BY name",
                        (NO_DATA, NO_DATA, NO_DATA),
                    ).fetchall()
                    images = {
                        _key(row["name"]): row["image_path"]
                        for row in conn.execute(
                            "SELECT name, image_path FROM artists "
                            "WHERE image_path IS NOT NULL AND image_path != ''"
                        ).fetchall()
                    }
            except sqlite3.Error:
                continue
            for row in rows:
                name = (row["name"] or "").strip()
                if not name or name == NO_DATA:
                    continue
                key = _key(name)
                item = merged.setdefault(key, {
                    "name": name,
                    "album_count": 0,
                    "track_count": 0,
                    "image_path": "",
                })
                item["album_count"] += int(row["album_count"] or 0)
                item["track_count"] += int(row["track_count"] or 0)
                if not item["image_path"]:
                    image = self.safe_file(images.get(key))
                    if image:
                        item["image_path"] = str(image)
        result = sorted(merged.values(), key=lambda a: _key(a["name"]))
        for artist in result:
            artist["image_url"] = (
                f"api/artists/cover?name={quote(artist['name'])}"
                if artist["image_path"] else None
            )
            artist["initials"] = _initials(artist["name"])
        return result

    def artist_albums(self, name: str) -> List[Dict[str, Any]]:
        return self.albums(artist=name)

    # ------------------------------------------------------------------
    # Genres
    # ------------------------------------------------------------------
    def genres(self) -> List[Dict[str, Any]]:
        merged: Dict[str, Dict[str, Any]] = {}
        for lib in self.libraries:
            try:
                with self._connect(lib) as conn:
                    rows = conn.execute(
                        "SELECT genre, COUNT(DISTINCT album) AS album_count, "
                        "COUNT(*) AS track_count, "
                        "MAX(CASE WHEN has_cover = 1 THEN cover_cache_path END) AS cover_path "
                        "FROM tracks WHERE genre NOT IN ('', ?) "
                        "GROUP BY genre",
                        (NO_DATA,),
                    ).fetchall()
            except sqlite3.Error:
                continue
            for row in rows:
                name = (row["genre"] or "").strip()
                if not name or name == NO_DATA:
                    continue
                item = merged.setdefault(_key(name), {
                    "name": name,
                    "album_count": 0,
                    "track_count": 0,
                    "cover_path": "",
                })
                item["album_count"] += int(row["album_count"] or 0)
                item["track_count"] += int(row["track_count"] or 0)
                if not item["cover_path"]:
                    cover = self.safe_file(row["cover_path"])
                    if cover:
                        item["cover_path"] = str(cover)
        result = sorted(merged.values(), key=lambda g: _key(g["name"]))
        for genre in result:
            genre["cover_url"] = (
                f"api/genres/cover?name={quote(genre['name'])}"
                if genre["cover_path"] else None
            )
        return result

    def genre_albums(self, name: str) -> List[Dict[str, Any]]:
        return self.albums(genre=name)

    # ------------------------------------------------------------------
    # Playlists
    # ------------------------------------------------------------------
    def playlists(self) -> List[Dict[str, Any]]:
        merged: Dict[str, Dict[str, Any]] = {}
        for lib in self.libraries:
            try:
                with self._connect(lib) as conn:
                    rows = conn.execute(
                        "SELECT p.uid, p.name, p.cover_path, "
                        "(SELECT COUNT(*) FROM playlist_tracks pt "
                        " WHERE pt.playlist_uid = p.uid) AS track_count "
                        "FROM playlists p"
                    ).fetchall()
            except sqlite3.Error:
                continue
            for row in rows:
                uid = row["uid"]
                if not uid or uid in merged:
                    continue
                cover = self.safe_file(row["cover_path"])
                merged[uid] = {
                    "uid": uid,
                    "name": row["name"] or "Playlist",
                    "track_count": int(row["track_count"] or 0),
                    "cover_path": str(cover) if cover else "",
                }
        result = sorted(merged.values(), key=lambda p: _key(p["name"]))
        for playlist in result:
            playlist["cover_url"] = (
                f"api/playlists/{playlist['uid']}/cover"
                if playlist["cover_path"] else None
            )
        return result

    def playlist(self, uid: str) -> Dict[str, Any]:
        playlist_meta = next(
            (p for p in self.playlists() if p["uid"] == uid), None
        )
        if playlist_meta is None:
            raise KeyError("Playlist not found")
        rows: List[sqlite3.Row] = []
        source: Optional[Library] = None
        for lib in self.libraries:
            try:
                with self._connect(lib) as conn:
                    found = conn.execute(
                        "SELECT * FROM playlist_tracks WHERE playlist_uid = ? "
                        "ORDER BY position",
                        (uid,),
                    ).fetchall()
            except sqlite3.Error:
                continue
            if found:
                rows = found
                source = lib
                break

        tracks: List[Dict[str, Any]] = []
        for row in rows:
            track = self._resolve_playlist_track(row, source)
            if track:
                tracks.append(track)
        playlist_meta["tracks"] = tracks
        playlist_meta["track_count"] = len(tracks)
        return playlist_meta

    def _resolve_playlist_track(
        self,
        row: sqlite3.Row,
        source: Optional[Library],
    ) -> Optional[Dict[str, Any]]:
        file_path = row["file_path"]
        if not file_path:
            return None
        candidates = []
        if source is not None:
            candidates.append(source)
        candidates.extend(lib for lib in self.libraries if lib is not source)
        for lib in candidates:
            try:
                with self._connect(lib) as conn:
                    track_row = conn.execute(
                        "SELECT * FROM tracks WHERE file_path = ? LIMIT 1",
                        (file_path,),
                    ).fetchone()
            except sqlite3.Error:
                continue
            if track_row:
                return self._track_json(track_row, lib)
        # The playlist entry remains visible even if the file was removed.
        return {
            "id": None,
            "title": row["title"] or Path(str(file_path)).name,
            "artist": row["artist"] or "",
            "album": row["album"] or "",
            "duration": 0.0,
            "track_no": row["position"] + 1 if row["position"] is not None else "",
            "disc_no": "1",
            "format": Path(str(file_path)).suffix.lstrip(".").upper(),
            "stream_url": None,
        }

    # ------------------------------------------------------------------
    # Playlist editing (the only write path; playlists are mirrored to every
    # configured library, exactly like the desktop application does).
    # ------------------------------------------------------------------
    def create_playlist(self, name: str) -> Dict[str, Any]:
        name = (name or "").strip()
        if not name:
            raise ValueError("Playlist name is empty")
        if len(name) > 200:
            name = name[:200]
        uid = uuid.uuid4().hex
        created = time.time()
        written = 0
        errors = []
        for lib in self.libraries:
            try:
                with self._connect_write(lib) as conn:
                    conn.execute(
                        "INSERT INTO playlists (uid, name, cover_path, created_at) "
                        "VALUES (?, ?, '', ?)",
                        (uid, name, created),
                    )
                    conn.commit()
                written += 1
            except Exception as exc:
                errors.append(f"{lib.root}: {exc}")
        if written == 0:
            raise OSError("; ".join(errors) or "Could not write playlist")
        return {
            "uid": uid,
            "name": name,
            "track_count": 0,
            "cover_url": None,
            "cover_path": "",
        }

    def add_track_to_playlist(self, uid: str, track_id: str) -> Dict[str, Any]:
        if not uid:
            raise KeyError("Playlist not found")
        lib, row, path = self.track(track_id)
        title = row["title"] or path.stem
        artist = row["artist"] or ""
        album = row["album"] or ""
        duration = float(row["duration"] or 0.0)
        file_path = row["file_path"]
        written = 0
        errors = []
        for target in self.libraries:
            try:
                with self._connect_write(target) as conn:
                    playlist = conn.execute(
                        "SELECT 1 FROM playlists WHERE uid = ?", (uid,)
                    ).fetchone()
                    if not playlist:
                        continue
                    position = conn.execute(
                        "SELECT COALESCE(MAX(position), -1) + 1 "
                        "FROM playlist_tracks WHERE playlist_uid = ?",
                        (uid,),
                    ).fetchone()[0]
                    conn.execute(
                        "INSERT INTO playlist_tracks "
                        "(playlist_uid, position, file_path, title, artist, album, duration) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (uid, int(position), file_path, title, artist, album, duration),
                    )
                    conn.commit()
                written += 1
            except Exception as exc:
                errors.append(f"{target.root}: {exc}")
        if written == 0:
            raise OSError("; ".join(errors) or "Could not add track to playlist")
        return self.playlist(uid)

    # ------------------------------------------------------------------
    # Tracks
    # ------------------------------------------------------------------
    def _track_json(self, row: sqlite3.Row, lib: Library) -> Dict[str, Any]:
        track_id = f"{lib.index}:{int(row['id'])}"
        path = Path(str(row["file_path"]))
        video_path = find_video_sibling(path)
        video_url = (
            f"api/tracks/{track_id}/video" if video_path is not None else None
        )
        cover_url = None
        if row["has_cover"] and row["cover_cache_path"]:
            if self.safe_file(row["cover_cache_path"]):
                cover_url = f"api/tracks/{track_id}/cover"
        if not cover_url and row["album"] and row["album_artist"]:
            cover_url = (
                f"api/albums/"
                f"{_encode_album_id(row['album_artist'], row['album'])}/cover"
            )
        return {
            "id": track_id,
            "title": row["title"] or path.stem,
            "artist": row["artist"] or "",
            "album": row["album"] or "",
            "album_artist": row["album_artist"] or "",
            "duration": float(row["duration"] or 0.0),
            "track_no": row["track_no"] or "",
            "disc_no": row["disc_no"] or "1",
            "format": path.suffix.lstrip(".").upper(),
            "stream_url": f"api/tracks/{track_id}/stream",
            "video_url": video_url,
            "video_format": video_path.suffix.lstrip(".").upper() if video_path else "",
            "cover_url": cover_url,
        }

    def track(self, track_id: str) -> Tuple[Library, sqlite3.Row, Path]:
        try:
            lib_text, id_text = track_id.split(":", 1)
            lib_index = int(lib_text)
            row_id = int(id_text)
            lib = self.libraries[lib_index]
        except Exception as exc:
            raise KeyError("Track not found") from exc
        with self._connect(lib) as conn:
            row = conn.execute(
                "SELECT * FROM tracks WHERE id = ?", (row_id,)
            ).fetchone()
        if row is None:
            raise KeyError("Track not found")
        path = self.safe_file(row["file_path"])
        if path is None:
            raise KeyError("Track file not found")
        return lib, row, path

    def track_cover(self, track_id: str) -> Path:
        _lib, row, _audio_path = self.track(track_id)
        if not row["has_cover"]:
            raise KeyError("Cover not found")
        path = self.safe_file(row["cover_cache_path"])
        if path is None:
            raise KeyError("Cover file not found")
        return path

    def video(self, track_id: str) -> Path:
        _lib, _row, audio_path = self.track(track_id)
        sibling = find_video_sibling(audio_path)
        if sibling is None:
            raise KeyError("Video not found")
        path = self.safe_file(sibling)
        if path is None:
            raise KeyError("Video file not found")
        if path.suffix.lower() not in VIDEO_EXTENSIONS:
            raise KeyError("Video not found")
        return path

    # ------------------------------------------------------------------
    # Artwork
    # ------------------------------------------------------------------
    def album_cover(self, album_id: str) -> Optional[Path]:
        album_artist, album = decode_album_id(album_id)
        return self.cover_for_album_key(album_artist, album)

    def artist_cover(self, name: str) -> Optional[Path]:
        for lib in self.libraries:
            try:
                with self._connect(lib) as conn:
                    row = conn.execute(
                        "SELECT image_path FROM artists WHERE LOWER(name) = LOWER(?) "
                        "AND image_path IS NOT NULL AND image_path != '' LIMIT 1",
                        (name,),
                    ).fetchone()
            except sqlite3.Error:
                continue
            path = self.safe_file(row["image_path"]) if row else None
            if path:
                return path
        return None

    def genre_cover(self, name: str) -> Optional[Path]:
        for lib in self.libraries:
            try:
                with self._connect(lib) as conn:
                    row = conn.execute(
                        "SELECT cover_cache_path FROM tracks WHERE LOWER(genre) = LOWER(?) "
                        "AND has_cover = 1 AND cover_cache_path IS NOT NULL "
                        "AND cover_cache_path != '' LIMIT 1",
                        (name,),
                    ).fetchone()
            except sqlite3.Error:
                continue
            path = self.safe_file(row["cover_cache_path"]) if row else None
            if path:
                return path
        return None

    def playlist_cover(self, uid: str) -> Optional[Path]:
        for lib in self.libraries:
            try:
                with self._connect(lib) as conn:
                    row = conn.execute(
                        "SELECT cover_path FROM playlists WHERE uid = ?",
                        (uid,),
                    ).fetchone()
            except sqlite3.Error:
                continue
            path = self.safe_file(row["cover_path"]) if row else None
            if path:
                return path
        return None


def _initials(name: str) -> str:
    words = [w for w in (name or "").split() if w]
    if not words:
        return "?"
    if len(words) == 1:
        return words[0][:2].upper()
    return (words[0][0] + words[-1][0]).upper()

