#!/usr/bin/env bash
#
# Starts the Malka streaming server and opens the web client in a browser.
#
# Usage:
#   ./run.sh --library /mnt/toshiba/Музыка
#   ./run.sh --library /mnt/music --library /mnt/toshiba/Музыка --port 8080
#
# Password: MALKA_SERVER_PASSWORD env variable (asked interactively if unset).
# Browser: xdg-open / $BROWSER / open. Set MALKA_NO_BROWSER=1 to only print URL.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REQUIREMENTS="$HERE/requirements.txt"

usage() {
    cat <<'EOF'
Usage: ./run.sh --library PATH [--library PATH ...] [--host HOST] [--port PORT]

Options are passed to malka_server. The browser is opened automatically at
http://<host>:<port> once the server answers.

Password: MALKA_SERVER_PASSWORD (or enter it when prompted).
EOF
}

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
    usage
    exit 0
fi

if ! command -v uv >/dev/null 2>&1; then
    echo "uv is required: https://docs.astral.sh/uv/" >&2
    exit 1
fi

if [[ $# -eq 0 || " $* " != *" --library "* ]]; then
    echo "At least one --library PATH is required." >&2
    usage >&2
    exit 1
fi

if [[ -z "${MALKA_SERVER_PASSWORD:-}" ]]; then
    if [[ -t 0 ]]; then
        read -r -s -p "Malka server password: " MALKA_SERVER_PASSWORD
        echo
    else
        echo "Set MALKA_SERVER_PASSWORD before running non-interactively." >&2
        exit 1
    fi
fi
export MALKA_SERVER_PASSWORD

HOST="0.0.0.0"
PORT="8080"
args=("$@")
for ((i = 0; i < ${#args[@]}; i++)); do
    case "${args[$i]}" in
        --host) HOST="${args[$((i + 1))]:-$HOST}" ;;
        --port) PORT="${args[$((i + 1))]:-$PORT}" ;;
    esac
done

# A wildcard bind is reachable through loopback for the local browser.
case "$HOST" in
    0.0.0.0|"") OPEN_HOST="127.0.0.1" ;;
    ::|"[::]") OPEN_HOST="[::1]" ;;
    *:*) OPEN_HOST="[$HOST]" ;;
    *) OPEN_HOST="$HOST" ;;
esac
URL="http://${OPEN_HOST}:${PORT}"

echo "Starting Malka streaming server at ${URL} ..."
echo "Libraries:"
for ((i = 0; i < ${#args[@]}; i++)); do
    if [[ "${args[$i]}" == "--library" ]]; then
        echo "  - ${args[$((i + 1))]:-}"
    fi
done

cd "$HERE"
uv run --with-requirements "$REQUIREMENTS" python -m malka_server "${args[@]}" &
SERVER_PID=$!

cleanup() {
    if kill -0 "$SERVER_PID" 2>/dev/null; then
        kill "$SERVER_PID" 2>/dev/null || true
        wait "$SERVER_PID" 2>/dev/null || true
    fi
}
trap cleanup INT TERM EXIT

# Wait until the login page answers; then open exactly this URL.
READY=0
for _ in $(seq 1 100); do
    if ! kill -0 "$SERVER_PID" 2>/dev/null; then
        echo "Server exited before becoming ready." >&2
        exit 1
    fi
    if curl -fsS -o /dev/null "${URL}/login" 2>/dev/null; then
        READY=1
        break
    fi
    sleep 0.2
done

if [[ "$READY" -ne 1 ]]; then
    echo "Server did not answer at ${URL} within 20 seconds." >&2
    exit 1
fi

echo
echo "Malka is running: ${URL}"
echo "Press Ctrl+C to stop the server."

if [[ "${MALKA_NO_BROWSER:-0}" != "1" ]]; then
    if [[ -n "${BROWSER:-}" ]]; then
        "$BROWSER" "$URL" >/dev/null 2>&1 || true
    elif command -v xdg-open >/dev/null 2>&1; then
        xdg-open "$URL" >/dev/null 2>&1 || true
    elif command -v open >/dev/null 2>&1; then
        open "$URL" >/dev/null 2>&1 || true
    else
        echo "No browser opener found; open ${URL} manually." >&2
    fi
fi

wait "$SERVER_PID"
