"""FastAPI application for the Malka mobile streaming server."""

from __future__ import annotations

import html
import mimetypes
from pathlib import Path
from typing import Optional
from urllib.parse import parse_qs

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.responses import Response

from .auth import Auth
from .catalog import AUDIO_EXTENSIONS, Catalog
from .streaming import stream_response


def _prefix(request: Request) -> str:
    value = (request.headers.get("x-forwarded-prefix") or "").strip()
    if value and not value.startswith("/"):
        value = "/" + value
    value = value.rstrip("/")
    return "" if value == "/" else value


def _url(prefix: str, path: str) -> str:
    if not prefix:
        return path
    if not path.startswith("/"):
        path = "/" + path
    return prefix + path


def create_app(
    catalog: Catalog,
    password: str,
    static_dir: Optional[Path] = None,
) -> FastAPI:
    auth = Auth(password)
    app = FastAPI(
        title="Malka Streaming",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    if static_dir is None:
        static_dir = Path(__file__).resolve().parent / "static"
    if not static_dir.is_dir():
        raise RuntimeError(f"Static directory not found: {static_dir}")
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

    def require_auth(request: Request) -> None:
        auth.require(request)

    # ------------------------------------------------------------------
    # Auth / pages
    # ------------------------------------------------------------------
    @app.get("/", response_class=HTMLResponse)
    async def index(request: Request):
        prefix = _prefix(request)
        if not auth.is_authenticated(request):
            return RedirectResponse(_url(prefix, "/login"), status_code=303)
        html = (static_dir / "index.html").read_text(encoding="utf-8")
        html = html.replace("__MALKA_BASE__", prefix + "/")
        return HTMLResponse(html)

    @app.get("/login", response_class=HTMLResponse)
    async def login_page(request: Request, error: str = ""):
        prefix = _prefix(request)
        if auth.is_authenticated(request):
            return RedirectResponse(_url(prefix, "/"), status_code=303)
        return HTMLResponse(_login_html(error, prefix))

    @app.post("/login", response_class=HTMLResponse)
    async def login(request: Request):
        prefix = _prefix(request)
        body = await request.body()
        try:
            fields = parse_qs(body.decode("utf-8", "replace"))
        except Exception:
            fields = {}
        password_value = (fields.get("password") or [""])[0]
        if not auth.check_password(password_value):
            return HTMLResponse(_login_html("Неверный пароль", prefix), status_code=401)
        response = RedirectResponse(_url(prefix, "/"), status_code=303)
        auth.set_session(response, request)
        return response

    @app.get("/logout")
    async def logout(request: Request):
        response = RedirectResponse(_url(_prefix(request), "/login"), status_code=303)
        auth.clear_session(response)
        return response

    @app.get("/favicon.ico")
    async def favicon():
        return Response(status_code=204)

    # ------------------------------------------------------------------
    # JSON API
    # ------------------------------------------------------------------
    @app.get("/api/artists")
    async def api_artists(_: None = Depends(require_auth)):
        return {"artists": catalog.artists()}

    @app.get("/api/artists/albums")
    async def api_artist_albums(name: str, _: None = Depends(require_auth)):
        return {"albums": catalog.artist_albums(name)}

    @app.get("/api/artists/cover")
    async def api_artist_cover(name: str, _: None = Depends(require_auth)):
        path = catalog.artist_cover(name)
        if not path:
            raise HTTPException(status_code=404, detail="No artist image")
        return _image_response(path)

    @app.get("/api/albums")
    async def api_albums(
        artist: Optional[str] = None,
        genre: Optional[str] = None,
        _: None = Depends(require_auth),
    ):
        return {"albums": catalog.albums(artist=artist, genre=genre)}

    @app.get("/api/albums/{album_id}")
    async def api_album(album_id: str, _: None = Depends(require_auth)):
        try:
            return catalog.album(album_id)
        except (KeyError, ValueError):
            raise HTTPException(status_code=404, detail="Album not found")

    @app.get("/api/albums/{album_id}/cover")
    async def api_album_cover(album_id: str, _: None = Depends(require_auth)):
        try:
            path = catalog.album_cover(album_id)
        except ValueError:
            path = None
        if not path:
            raise HTTPException(status_code=404, detail="No cover")
        return _image_response(path)

    @app.get("/api/genres")
    async def api_genres(_: None = Depends(require_auth)):
        return {"genres": catalog.genres()}

    @app.get("/api/genres/albums")
    async def api_genre_albums(name: str, _: None = Depends(require_auth)):
        return {"albums": catalog.genre_albums(name)}

    @app.get("/api/genres/cover")
    async def api_genre_cover(name: str, _: None = Depends(require_auth)):
        path = catalog.genre_cover(name)
        if not path:
            raise HTTPException(status_code=404, detail="No cover")
        return _image_response(path)

    @app.get("/api/playlists")
    async def api_playlists(_: None = Depends(require_auth)):
        return {"playlists": catalog.playlists()}

    @app.post("/api/playlists")
    async def api_create_playlist(request: Request, _: None = Depends(require_auth)):
        try:
            body = await request.json()
        except Exception:
            raise HTTPException(status_code=400, detail="Invalid JSON")
        name = str((body or {}).get("name", "")).strip()
        try:
            return catalog.create_playlist(name)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except OSError:
            raise HTTPException(status_code=500, detail="Could not write playlist")

    @app.post("/api/playlists/{uid}/tracks")
    async def api_add_playlist_track(
        uid: str, request: Request, _: None = Depends(require_auth)
    ):
        try:
            body = await request.json()
        except Exception:
            raise HTTPException(status_code=400, detail="Invalid JSON")
        track_id = str((body or {}).get("track_id", ""))
        try:
            return catalog.add_track_to_playlist(uid, track_id)
        except KeyError:
            raise HTTPException(status_code=404, detail="Playlist or track not found")
        except OSError:
            raise HTTPException(status_code=500, detail="Could not write playlist")

    @app.get("/api/playlists/{uid}")
    async def api_playlist(uid: str, _: None = Depends(require_auth)):
        try:
            return catalog.playlist(uid)
        except KeyError:
            raise HTTPException(status_code=404, detail="Playlist not found")

    @app.get("/api/playlists/{uid}/cover")
    async def api_playlist_cover(uid: str, _: None = Depends(require_auth)):
        path = catalog.playlist_cover(uid)
        if not path:
            raise HTTPException(status_code=404, detail="No cover")
        return _image_response(path)

    @app.get("/api/tracks/{track_id}/cover")
    async def api_track_cover(track_id: str, _: None = Depends(require_auth)):
        try:
            path = catalog.track_cover(track_id)
        except KeyError:
            raise HTTPException(status_code=404, detail="Cover not found")
        return _image_response(path)

    @app.api_route("/api/tracks/{track_id}/stream", methods=["GET", "HEAD"])
    async def api_stream(track_id: str, request: Request, _: None = Depends(require_auth)):
        try:
            _lib, _row, path = catalog.track(track_id)
        except KeyError:
            raise HTTPException(status_code=404, detail="Track not found")
        if path.suffix.lower() not in AUDIO_EXTENSIONS:
            raise HTTPException(status_code=415, detail="Not an audio file")
        return stream_response(request, path)

    @app.api_route("/api/tracks/{track_id}/video", methods=["GET", "HEAD"])
    async def api_video(track_id: str, request: Request, _: None = Depends(require_auth)):
        try:
            path = catalog.video(track_id)
        except KeyError:
            raise HTTPException(status_code=404, detail="Video not found")
        return stream_response(request, path, force_video=True)

    @app.get("/api/tracks/{track_id}")
    async def api_track(track_id: str, _: None = Depends(require_auth)):
        try:
            lib, row, _path = catalog.track(track_id)
        except KeyError:
            raise HTTPException(status_code=404, detail="Track not found")
        return catalog._track_json(row, lib)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data:; media-src 'self' blob:; "
            "style-src 'self' 'unsafe-inline'; script-src 'self'; "
            "connect-src 'self'; frame-ancestors 'none'",
        )
        return response

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        if request.url.path.startswith("/api/"):
            return JSONResponse(
                {"error": exc.detail}, status_code=exc.status_code
            )
        return HTMLResponse(
            f"<h1>{exc.status_code}</h1><p>{html.escape(str(exc.detail))}</p>",
            status_code=exc.status_code,
        )

    return app


def _image_response(path: Path) -> FileResponse:
    media_type = mimetypes.guess_type(str(path))[0] or "image/jpeg"
    return FileResponse(
        path,
        media_type=media_type,
        headers={"Cache-Control": "private, max-age=86400"},
    )


def _login_html(error: str = "", prefix: str = "") -> str:
    error_html = f'<p class="error">{html.escape(error)}</p>' if error else ""
    base = (prefix + "/") if prefix else "/"
    return f"""<!doctype html>
<html lang="ru" data-theme="dark">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
  <meta name="theme-color" content="#0d1117">
  <title>Malka — вход</title>
  <base href="{html.escape(base)}">
  <link rel="icon" type="image/png" href="static/malka.png">
  <link rel="apple-touch-icon" href="static/malka.png">
  <link rel="stylesheet" href="static/style.css">
  <script src="static/login.js"></script>
</head>
<body class="login-page">
  <main class="login-card">
    <img class="login-logo" src="static/malka.png" alt="">
    <h1>Malka</h1>
    <p class="muted">Введите пароль сервера</p>
    {error_html}
    <form method="post" action="login" autocomplete="current-password">
      <input type="password" name="password" placeholder="Пароль" autofocus required>
      <button type="submit">Войти</button>
    </form>
  </main>
</body>
</html>"""
