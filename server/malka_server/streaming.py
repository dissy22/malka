"""HTTP progressive streaming with byte ranges; no transcoding."""

from __future__ import annotations

import mimetypes
import os
from pathlib import Path
from urllib.parse import quote
from typing import Iterator, Optional, Tuple

from starlette.requests import Request
from starlette.responses import Response, StreamingResponse

VIDEO_TYPES = {
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".mkv": "video/x-matroska",
    ".webm": "video/webm",
    ".mov": "video/quicktime",
    ".avi": "video/x-msvideo",
    ".flv": "video/x-flv",
    ".wmv": "video/x-ms-wmv",
    ".ts": "video/mp2t",
    ".mpg": "video/mpeg",
    ".mpeg": "video/mpeg",
}

AUDIO_TYPES = {
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".mp4": "audio/mp4",
    ".aac": "audio/aac",
    ".flac": "audio/flac",
    ".ogg": "audio/ogg",
    ".oga": "audio/ogg",
    ".opus": "audio/opus",
    ".wav": "audio/wav",
    ".wave": "audio/wav",
    ".aiff": "audio/aiff",
    ".aif": "audio/aiff",
    ".wv": "audio/x-wavpack",
    ".ape": "audio/x-ape",
    ".alac": "audio/mp4",
}

CHUNK_SIZE = 64 * 1024


def content_type_for(path: Path, force_video: bool = False) -> str:
    suffix = path.suffix.lower()
    if force_video and suffix in VIDEO_TYPES:
        return VIDEO_TYPES[suffix]
    if suffix in AUDIO_TYPES:
        return AUDIO_TYPES[suffix]
    if suffix in VIDEO_TYPES:
        return VIDEO_TYPES[suffix]
    guessed, _ = mimetypes.guess_type(str(path))
    return guessed or "application/octet-stream"


def parse_range(header: Optional[str], size: int) -> Optional[Tuple[int, int]]:
    """Returns an inclusive (start, end) range, or None when absent/invalid."""
    if not header or not header.strip().lower().startswith("bytes="):
        return None
    spec = header.split("=", 1)[1].split(",", 1)[0].strip()
    if "-" not in spec:
        return None
    start_text, end_text = spec.split("-", 1)
    start_text = start_text.strip()
    end_text = end_text.strip()
    try:
        if start_text == "":
            if end_text == "":
                return None
            length = int(end_text)
            if length <= 0:
                return None
            start = max(0, size - length)
            end = size - 1
        else:
            start = int(start_text)
            end = int(end_text) if end_text else size - 1
    except ValueError:
        return None
    if start < 0 or start >= size:
        return None
    if end < start:
        return None
    return start, min(end, size - 1)


def _iter_file(path: Path, start: int, end: int) -> Iterator[bytes]:
    remaining = end - start + 1
    with open(path, "rb") as handle:
        handle.seek(start)
        while remaining > 0:
            chunk = handle.read(min(CHUNK_SIZE, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
            yield chunk


def stream_response(request: Request, path: Path, force_video: bool = False) -> Response:
    size = path.stat().st_size
    media_type = content_type_for(path, force_video=force_video)
    headers = {
        "Accept-Ranges": "bytes",
        "Cache-Control": "private, max-age=3600",
        "Content-Disposition": f"inline; filename*=UTF-8''{quote(path.name)}",
        "X-Content-Type-Options": "nosniff",
    }
    range_header = request.headers.get("range")
    is_head = request.method.upper() == "HEAD"

    if range_header:
        parsed = parse_range(range_header, size)
        if parsed is None:
            headers["Content-Range"] = f"bytes */{size}"
            return Response(status_code=416, headers=headers)
        start, end = parsed
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
        headers["Content-Length"] = str(end - start + 1)
        if is_head:
            return Response(status_code=206, headers=headers, media_type=media_type)
        return StreamingResponse(
            _iter_file(path, start, end),
            status_code=206,
            headers=headers,
            media_type=media_type,
        )

    headers["Content-Length"] = str(size)
    if is_head:
        return Response(status_code=200, headers=headers, media_type=media_type)
    return StreamingResponse(
        _iter_file(path, 0, size - 1) if size else iter(()),
        status_code=200,
        headers=headers,
        media_type=media_type,
    )


def last_modified(path: Path) -> str:
    from email.utils import formatdate

    return formatdate(os.path.getmtime(path), usegmt=True)
