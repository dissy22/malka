"""Video helpers: video imports, sibling lookup and cover extraction."""
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from malka.config import config
from malka.library import UNSORTED_ALBUM, UNSORTED_ARTIST, UNSORTED_FOLDER

VIDEO_EXTS = {".mp4", ".mkv", ".webm", ".mov", ".m4v", ".avi", ".flv", ".wmv", ".ts", ".mpg", ".mpeg"}
VIDEO_SUFFIX = "-vid"

_NAME_SPLIT = re.compile(r"\s+-\s+")
_DURATION_RE = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")
_AUDIO_RE = re.compile(r"Audio:\s*([A-Za-z0-9_]+)")


def is_video_file(path) -> bool:
    return Path(str(path)).suffix.lower() in VIDEO_EXTS


def parse_video_name(path) -> Tuple[str, str]:
    """Returns (artist, title) from a file name.

    "Some Artist - Some track name.mp4" -> ("Some Artist", "Some track name")
    Anything else -> ("", "<file stem>")
    """
    stem = Path(str(path)).stem
    match = _NAME_SPLIT.search(stem)
    if match:
        artist = stem[: match.start()].strip()
        title = stem[match.end():].strip()
        if artist and title:
            return artist, title
    return "", stem


def find_video_sibling(audio_path) -> Optional[Path]:
    """Finds "<audio stem>-vid.<video ext>" next to an audio file."""
    if not audio_path:
        return None
    path = Path(str(audio_path))
    if not path.stem:
        return None
    for ext in VIDEO_EXTS:
        candidate = path.with_name(path.stem + VIDEO_SUFFIX + ext)
        try:
            if candidate.is_file():
                return candidate
        except OSError:
            continue
    return None


def _ffmpeg() -> Optional[Path]:
    from malka.importer import find_ffmpeg_executable

    exe = find_ffmpeg_executable()
    if exe and Path(exe).exists():
        return Path(exe)
    return None


def probe_media(video_path) -> Dict[str, Any]:
    """Reads duration / audio codec / audio presence from FFmpeg's banner."""
    ffmpeg = _ffmpeg()
    info: Dict[str, Any] = {"duration": 0.0, "audio_codec": "", "has_audio": False}
    if not ffmpeg:
        return info
    try:
        proc = subprocess.run(
            [str(ffmpeg), "-hide_banner", "-i", str(video_path)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
            check=False,
        )
    except Exception:
        return info
    text = proc.stderr or ""
    match = _DURATION_RE.search(text)
    if match:
        hours, minutes, seconds = match.groups()
        info["duration"] = int(hours) * 3600 + int(minutes) * 60 + float(seconds)
    audio = _AUDIO_RE.search(text)
    if audio:
        info["audio_codec"] = audio.group(1).lower()
        info["has_audio"] = True
    return info


def extract_cover(video_path, out_path, position_sec: Optional[float] = None) -> bool:
    """Grabs a frame from the middle of the video and center-crops it square."""
    ffmpeg = _ffmpeg()
    if not ffmpeg:
        return False
    info = probe_media(video_path)
    if position_sec is None:
        duration = float(info.get("duration") or 0.0)
        position_sec = duration / 2.0 if duration > 1 else 0.0
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".raw.jpg")
    cmd = [
        str(ffmpeg), "-nostdin", "-y", "-loglevel", "error",
        "-ss", f"{max(0.0, float(position_sec)):.3f}",
        "-i", str(video_path),
        "-frames:v", "1", "-q:v", "2",
        str(tmp),
    ]
    try:
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=120, check=False)
        if not tmp.exists() or tmp.stat().st_size == 0:
            return False
        from PIL import Image

        with Image.open(str(tmp)) as img:
            img = img.convert("RGB")
            width, height = img.size
            side = min(width, height)
            left = (width - side) // 2
            top = (height - side) // 2
            img = img.crop((left, top, left + side, top + side))
            img.save(str(out), format="JPEG", quality=90, optimize=True)
        return out.exists()
    except Exception:
        return False
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except Exception:
            pass


def extract_audio(video_path, dest_base: Path) -> Tuple[Optional[Path], str]:
    """Extracts the audio stream into dest_base (.m4a/.mp3). No video re-encode."""
    ffmpeg = _ffmpeg()
    if not ffmpeg:
        return None, "FFmpeg was not found."
    info = probe_media(video_path)
    if not info.get("has_audio"):
        return None, "This video has no audio track."

    codec = info.get("audio_codec", "")
    attempts = []
    if codec == "mp3":
        attempts.append((".mp3", ["-vn", "-c:a", "copy"]))
    elif codec == "aac":
        # Prefer a lossless stream copy; fall back to encoding if the container
        # does not allow it.
        attempts.append((".m4a", ["-vn", "-c:a", "copy"]))
        attempts.append((".m4a", ["-vn", "-c:a", "aac", "-b:a", "256k"]))
    elif codec == "alac":
        attempts.append((".m4a", ["-vn", "-c:a", "copy"]))
        attempts.append((".m4a", ["-vn", "-c:a", "alac"]))
    else:
        attempts.append((".m4a", ["-vn", "-c:a", "aac", "-b:a", "256k"]))
    if not attempts:
        attempts.append((".m4a", ["-vn", "-c:a", "aac", "-b:a", "256k"]))

    last_error = "Could not extract audio."
    for ext, args in attempts:
        dest = dest_base.parent / (dest_base.name + ext)
        cmd = [str(ffmpeg), "-nostdin", "-y", "-loglevel", "error",
               "-i", str(video_path), "-map", "0:a:0"] + args + [str(dest)]
        try:
            proc = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                  text=True, timeout=600, check=False)
            if proc.returncode == 0 and dest.exists() and dest.stat().st_size > 0:
                return dest, ""
            reason = (proc.stderr or "").strip().splitlines()
            last_error = reason[-1] if reason else last_error
            try:
                dest.unlink(missing_ok=True)
            except Exception:
                pass
        except Exception as exc:
            last_error = f"Could not extract audio: {exc}"
    return None, last_error


def import_video_file(
    video_path,
    title: str,
    artist: str,
    track_no: int,
    library_root,
    db_conn,
    include_video: bool,
    genre: str = "",
    year: str = "",
) -> Tuple[bool, str, Optional[Path]]:
    """Imports one video into <library>/Unsorted tracks (audio + optional -vid)."""
    from malka.organizer import sanitize_filename
    from malka.tags import read_tags, write_tags
    from malka.db import upsert_track

    source = Path(str(video_path))
    if not source.is_file():
        return False, f"File not found: {source}", None

    dest_dir = Path(str(library_root)) / UNSORTED_FOLDER
    try:
        dest_dir.mkdir(parents=True, exist_ok=True)
    except Exception as exc:
        return False, f"Cannot create {dest_dir}: {exc}", None

    safe_title = sanitize_filename(title or source.stem)
    base = dest_dir / f"{int(track_no):02d}. {safe_title}"
    counter = 1
    while any((dest_dir / (base.name + ext)).exists() for ext in (".m4a", ".mp3")):
        counter += 1
        base = dest_dir / f"{int(track_no):02d}. {safe_title} ({counter})"

    cover_path = None
    try:
        with tempfile.TemporaryDirectory(prefix="malka_video_") as tmp_dir:
            cover = Path(tmp_dir) / "cover.jpg"
            if extract_cover(source, cover):
                cover_path = cover

            audio, err = extract_audio(source, base)
            if audio is None:
                return False, err, None

            write_tags(
                str(audio),
                title=title or source.stem,
                artist=artist or "Unknown Artist",
                album_artist=UNSORTED_ARTIST,
                album=UNSORTED_ALBUM,
                year=year or "",
                genre=genre or "",
                track_no=str(int(track_no)),
                disc_no="1",
                disc_total="1",
                compilation=1,
                new_cover_path=str(cover_path) if cover_path and cover_path.exists() else None,
            )

            if include_video:
                video_dest = audio.with_name(audio.stem + VIDEO_SUFFIX + source.suffix.lower())
                if source.resolve() != video_dest.resolve():
                    shutil.copy2(str(source), str(video_dest))

            tags = read_tags(str(audio))
            from malka.organizer import is_track_organized

            tags["is_organized"] = 1 if is_track_organized(
                tags, [str(library_root)], config.track_naming_format
            ) else 0
            upsert_track(db_conn, tags)
            db_conn.commit()
            return True, "Imported", audio
    except Exception as exc:
        return False, str(exc), None
