# Malka streaming server

Небольшой сервер, который отдаёт музыку и видео из существующих библиотек
Malka в мобильный веб-клиент. Он не импортирует треки и не сканирует
библиотеку; единственные записи — создание плейлистов и добавление в них
треков по команде из веб-клиента.

## Что умеет

- Браузинг: исполнители → альбомы, альбомы, жанры → альбомы, плейлисты.
- Воспроизведение аудио в браузере: play/pause, следующий/предыдущий, seek.
- Полноэкранный «Now Playing» с обложкой, метаданными, перемоткой и
  управлением; сворачивается в мини-плеер.
- Видео для треков, у которых рядом лежит `<имя>-vid.<ext>`: нажатие на
  обложку в Now Playing запускает видео с текущей позиции аудио, после
  закрытия аудио продолжает с позиции видео.
- Создание плейлистов с телефона и добавление треков в них; плейлисты
  дублируются во все подключённые библиотеки, как в desktop-приложении.
- Обложки альбомов, фото исполнителей и обложки плейлистов из `.malka`.
- Две темы, как в Malka: тёмная и светлая.
- Мобильная вёрстка: нижняя навигация, мини-плеер, Media Session (экран
  блокировки/наушники).
- Один общий пароль на сервер, сессия в HttpOnly-cookie.
- HTTP progressive streaming с `Range` — перемотка работает без ffmpeg.

Чего нет: импорта, статистики, транскодирования, поиска и очереди
(по договорённости — минимальный плеер). Видео отдаётся оригинальным файлом,
без перекодирования: браузер должен поддерживать его кодек (обычно MP4/H.264
и WebM).


## Быстрый запуск (скрипт)

Самый простой вариант — `run.sh`: он поднимает сервер через `uv`, ждёт
готовности и сам открывает веб-интерфейс в браузере по этому же адресу.

```bash
cd server
export MALKA_SERVER_PASSWORD='мой-пароль'
./run.sh --library /mnt/toshiba/Музыка
```

Пароль можно не экспортировать — скрипт спросит его в терминале. Если браузер
открывать не нужно (например, сервер запускается по ssh), добавь
`MALKA_NO_BROWSER=1`.

Порт и хост передаются как обычно:

```bash
./run.sh --library /mnt/toshiba/Музыка --host 0.0.0.0 --port 8080
```

Остановка — `Ctrl+C`, вместе с сервером.

## Установка

Нужен Python 3.10+ и `uv` (как и для самого Malka). Отдельный venv и `pip`
не нужны:

```bash
cd server

# зависимости подтянутся uv в его кэш/окружение
uv run --with-requirements requirements.txt python -m malka_server \
  --library /mnt/music \
  --library /mnt/toshiba \
  --host 0.0.0.0 \
  --port 8080
```

Пароль можно передать аргументом или переменной окружения (второе удобнее для
systemd):

```bash
export MALKA_SERVER_PASSWORD='мой-пароль'
uv run --with-requirements requirements.txt python -m malka_server \
  --library /mnt/music --host 0.0.0.0 --port 8080
```

`--library` можно указывать несколько раз. Путь — либо корень библиотеки
(`/mnt/music`), либо сама папка `.malka` (`/mnt/music/.malka`).

Открыть с телефона: `http://<ip-сервера>:8080` и ввести пароль.

Если сервер запускается не из папки `server`, добавьте её в `PYTHONPATH`:

```bash
PYTHONPATH=/path/to/malka/server uv run --with-requirements server/requirements.txt \
  python -m malka_server --library /mnt/music
```

## RISC-V

Зависимости подобраны так, чтобы на riscv64 не тянуть лишние native-модули:

- `uvicorn` ставится **без** extra `[standard]` — не нужны `uvloop` и
  `httptools`;
- нет Pillow, ffmpeg, numpy и прочих бинарных библиотек;
- стриминг, Range и авторизация реализованы на стандартной библиотеке Python.

Единственная compiled-зависимость — `pydantic-core`, которую тянет FastAPI 0.110+.
Варианты для riscv64:

1. системные пакеты `python3-fastapi` / `python3-pydantic-core` /
   `python3-uvicorn` из дистрибутива;
2. поставить `rustc`/`cargo` и дать pip собрать `pydantic-core`;
3. для Python 3.10–3.12 использовать `requirements-riscv.txt` — там FastAPI
   0.95 и Pydantic 1.x с чистым Python-fallback, без Rust и native-модулей:

```bash
uv run --with-requirements requirements-riscv.txt python -m malka_server ...
```

Сервер не использует модели Pydantic, поэтому обе ветки ведут себя одинаково.

## Запись плейлистов

Сервер пишет только в `.malka/library.db` подключённых библиотек. Новый
плейлист создаётся во всех библиотеках сразу (как и desktop Malka), чтобы он
был виден с любого устройства. Для CIFS-шары обязательна опция монтирования
`nobrl`, иначе SQLite не сможет записать плейлист.


## Reverse proxy / подпуть

Сервер поддерживает работу за nginx по подпути (например
`https://dps.com.ru/nas-malka/`). Достаточно передавать заголовок
`X-Forwarded-Prefix`:

```nginx
location = /nas-malka { return 301 /nas-malka/; }

location /nas-malka/ {
    proxy_pass http://127.0.0.1:8090/;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Prefix /nas-malka;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_buffering off;
    proxy_read_timeout 3600s;
}
```

Приложение само подставляет `<base href="/nas-malka/">`, поэтому CSS, JS,
API, обложки и видеопоток работают по этому адресу. Сервер при этом слушает
только `127.0.0.1:8090`.

## Безопасность

- Пароль передаётся по HTTP в открытом виде, если не настроен HTTPS. Для
  выхода за пределы доверенной LAN поставьте reverse proxy (nginx/caddy) с TLS
  и оставьте сервер на `127.0.0.1`.
- Cookie сессии подписана HMAC от пароля; смена пароля завершает все сессии.
- Сервер отдаёт только файлы, которые находятся внутри указанных библиотек;
  пути из БД проверяются на выход за корень.

## Форматы

Отдаются оригинальные файлы без транскодирования. Браузер сам решает, что
играть: MP3/AAC/FLAC обычно поддерживаются, ALAC/APE/WV могут не играть. В
этом случае клиент покажет сообщение «Формат не поддерживается браузером».

## API (кратко)

Все `/api/*` требуют cookie, полученную через `/login`.

```
GET /api/artists
GET /api/artists/albums?name=...
GET /api/artists/cover?name=...
GET /api/albums[?artist=...|?genre=...]
GET /api/albums/{id}
GET /api/albums/{id}/cover
GET /api/genres
GET /api/genres/albums?name=...
GET /api/genres/cover?name=...
GET /api/playlists
GET /api/playlists/{uid}
GET /api/playlists/{uid}/cover
POST /api/playlists                    {"name": "..."}
POST /api/playlists/{uid}/tracks       {"track_id": "..."}
GET /api/tracks/{track_id}
GET /api/tracks/{track_id}/stream   (Range/HEAD)
GET /api/tracks/{track_id}/video    (Range/HEAD; 404 if no -vid sibling)
```

## Тесты

```bash
cd server
uv run --with-requirements requirements-dev.txt python -m unittest tests.test_server -v
```

## systemd (пример)

```ini
[Unit]
Description=Malka streaming server
After=network-online.target

[Service]
User=malka
Environment=MALKA_SERVER_PASSWORD=change-me
WorkingDirectory=/opt/malka/server
ExecStart=/usr/local/bin/uv run --with-requirements requirements.txt \
  python -m malka_server --library /mnt/music --host 0.0.0.0 --port 8080
Restart=on-failure

[Install]
WantedBy=multi-user.target
```
