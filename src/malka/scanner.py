import os
from pathlib import Path
from typing import Iterable, List, Optional, Set, Tuple, Union

from PyQt6.QtCore import QThread, pyqtSignal

from malka.config import NO_DATA, config
from malka.db import (
    delete_missing_tracks,
    get_cached_mtimes,
    get_connection,
    upsert_track,
)
from malka.formats import LIBRARY_EXTS
from malka.organizer import refresh_organization_flags
from malka.tags import read_tags

#: The library stores only MP3, AAC/ALAC-in-M4A and FLAC files.
SUPPORTED_EXTS = LIBRARY_EXTS


class LibraryScanner(QThread):
    progress = pyqtSignal(int, int, str)  # current, total, current_filename
    status_text = pyqtSignal(str)
    finished_scan = pyqtSignal(int, int)  # total_scanned, deleted_count
    error = pyqtSignal(str)

    def __init__(
        self,
        library_path: Union[str, Path, Iterable[str]],
        db_path: Optional[str] = None,
        force_rescan: bool = False,
        naming_format: Optional[str] = None,
        delete_scope: Optional[Iterable[str]] = None,
        libraries: Optional[List[Tuple[str, str]]] = None,
    ):
        super().__init__()
        self.libraries: List[Tuple[str, str]] = []
        if libraries:
            self.libraries = [(str(root), str(db)) for root, db in libraries if root and db]
        else:
            if isinstance(library_path, (str, Path)):
                paths = [str(library_path)]
            else:
                paths = [str(p) for p in library_path if p]
            if db_path:
                self.libraries = [(p, db_path) for p in paths]
        self.library_paths: List[str] = [root for root, _ in self.libraries]
        self.library_path = self.library_paths[0] if self.library_paths else ""
        self.db_path = db_path or (self.libraries[0][1] if self.libraries else "")
        self.force_rescan = force_rescan
        self.delete_scope: List[str] = [str(p) for p in delete_scope] if delete_scope else list(self.library_paths)
        self.naming_format = naming_format
        self._is_cancelled = False

    def cancel(self):
        self._is_cancelled = True

    def _collect_files(self, root: Path) -> List[str]:
        files: List[str] = []
        for walk_root, _, names in os.walk(str(root)):
            if self._is_cancelled:
                return files
            for name in names:
                if Path(name).suffix.lower() not in SUPPORTED_EXTS:
                    continue
                files.append(os.path.join(walk_root, name))
        return files

    def _scan_group(self, root: Path, db_path: str, files: List[str], report=None) -> Tuple[int, int]:
        """Scans one library root into its own database. Returns (total, deleted)."""
        conn = get_connection(db_path)
        deleted_count = 0
        try:
            cached_mtimes = {} if self.force_rescan else get_cached_mtimes(conn)
            # Cached artwork can disappear when the app data folder changes
            # (e.g. another AppImage location). Re-read those tracks even if
            # their mtime did not change.
            missing_cover_paths: Set[str] = set()
            try:
                for row in conn.execute(
                    "SELECT file_path, cover_cache_path FROM tracks "
                    "WHERE has_cover = 1 AND cover_cache_path IS NOT NULL "
                    "AND cover_cache_path != ''"
                ):
                    cover = row["cover_cache_path"]
                    if not Path(cover).exists():
                        missing_cover_paths.add(row["file_path"])
            except Exception:
                pass
            scanned_paths: Set[str] = set()

            for file_path in files:
                if self._is_cancelled:
                    break
                if report is not None:
                    report(Path(file_path).name)
                resolved_path = str(Path(file_path).resolve())
                scanned_paths.add(resolved_path)
                try:
                    curr_mtime = os.path.getmtime(file_path)
                except Exception:
                    curr_mtime = 0.0
                if (
                    not self.force_rescan
                    and resolved_path in cached_mtimes
                    and resolved_path not in missing_cover_paths
                ):
                    if abs(cached_mtimes[resolved_path] - curr_mtime) < 0.01:
                        continue
                try:
                    track_data = read_tags(
                        file_path, cover_dir=Path(root) / ".malka" / "covers"
                    )
                    upsert_track(conn, track_data)
                except Exception as exc:
                    print(f"Failed to scan {file_path}: {exc}")

            conn.commit()

            # Detect compilations inside this library only.
            cursor = conn.cursor()
            cursor.execute("""
                SELECT album FROM tracks
                WHERE album_artist = ? OR album_artist = artist
                GROUP BY album
                HAVING COUNT(DISTINCT artist) > 1 AND album != ?
            """, (NO_DATA, NO_DATA))
            for row in cursor.fetchall():
                cursor.execute("""
                    UPDATE tracks
                    SET album_artist = 'Various Artists', compilation = 1
                    WHERE album = ? AND (album_artist = ? OR album_artist = artist)
                """, (row["album"], NO_DATA))
            conn.commit()

            self.status_text.emit("Synchronizing deleted files...")
            deleted_count = delete_missing_tracks(conn, scanned_paths, roots=[str(root)])

            template = self.naming_format or getattr(config, "track_naming_format", "<track_no>. <title>")
            try:
                refresh_organization_flags(conn, [str(root)], template)
            except Exception as exc:
                print(f"Failed to refresh organization flags: {exc}")

            return len(files), deleted_count
        finally:
            conn.close()

    def run(self):
        pairs: List[Tuple[Path, str, List[str]]] = []
        missing_roots: List[Path] = []
        total_files = 0

        self.status_text.emit("Searching for audio files...")
        for root_str, db_path in self.libraries:
            root = Path(root_str)
            if not root.exists() or not root.is_dir():
                missing_roots.append(root)
                continue
            files = self._collect_files(root)
            total_files += len(files)
            pairs.append((root, db_path, files))

        if not pairs:
            if self.libraries:
                self.error.emit(
                    f"Specified path does not exist or is not a directory: {self.library_path}"
                )
            else:
                self.error.emit("No music library folders configured.")
            return

        scanned_total = 0
        deleted_total = 0

        try:
            current = 0

            def report(name: str) -> None:
                nonlocal current
                current += 1
                self.progress.emit(current, total_files, name)

            for root, db_path, files in pairs:
                scanned, deleted = self._scan_group(root, db_path, files, report)
                scanned_total += scanned
                deleted_total += deleted
                if self._is_cancelled:
                    return

            # Tracks on currently unavailable roots must not be dropped.
            for missing_root in missing_roots:
                print(f"Library is not available, keeping its tracks: {missing_root}")

            self.finished_scan.emit(scanned_total, deleted_total)
        except Exception as e:
            self.error.emit(f"Error during scan: {e}")
