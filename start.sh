#!/usr/bin/env bash
# Start the Secure Local Document Q&A app with one command.
#
#   ./start.sh           start the app (passphrase from the Keychain, or asked for)
#   ./start.sh --build   rebuild the image first (after code changes)
#   ./start.sh stop      stop the app
#
# The passphrase is passed only to this run. It is never written to a file
# or left in your shell afterwards.

set -euo pipefail
cd "$(dirname "$0")"

APP_URL="http://localhost:8000"
OLLAMA_URL="http://127.0.0.1:11434/api/version"

# ---- stop ------------------------------------------------------------------
if [ "${1:-}" = "stop" ]; then
    # compose needs the variable to be set, but stopping never uses its value
    RAG_PASSPHRASE=unused docker compose down
    echo "Stopped."
    exit 0
fi

# ---- helper: wait until a command succeeds, up to N seconds ------------------
wait_for() {  # wait_for <seconds> <message> <command...>
    local secs="$1" msg="$2"; shift 2
    local i=0
    until "$@" >/dev/null 2>&1; do
        if [ "$i" -ge "$secs" ]; then return 1; fi
        if [ "$i" -eq 0 ]; then printf '%s' "$msg"; fi
        printf '.'
        sleep 2; i=$((i + 2))
    done
    [ "$i" -gt 0 ] && echo " ready."
    return 0
}

# ---- 1. settings file --------------------------------------------------------
if [ ! -f .env ]; then
    echo "No .env file. Copy .env.example to .env and fill in DOCRAG_SECRET_KEY first."
    exit 1
fi

# ---- 2. Docker ---------------------------------------------------------------
if ! docker info >/dev/null 2>&1; then
    open -a Docker 2>/dev/null || true
    if ! wait_for 120 "Starting Docker" docker info; then
        echo; echo "Docker did not start. Open Docker Desktop yourself and run this again."
        exit 1
    fi
fi

# ---- 3. Ollama ---------------------------------------------------------------
if ! curl -sf "$OLLAMA_URL" >/dev/null 2>&1; then
    open -a Ollama 2>/dev/null || true
    if ! wait_for 60 "Starting Ollama" curl -sf "$OLLAMA_URL"; then
        echo; echo "Ollama did not start. Open the Ollama app yourself and run this again."
        exit 1
    fi
fi

# ---- 4. passphrase -------------------------------------------------------------
# From the macOS Keychain if it was saved there once with:
#   security add-generic-password -a "$USER" -s docrag-passphrase -w
# otherwise asked for with hidden input (paste with Cmd+V).
RAG_PASSPHRASE="$(security find-generic-password -a "${USER:-$(id -un)}" -s docrag-passphrase -w 2>/dev/null || true)"
if [ -n "$RAG_PASSPHRASE" ]; then
    echo "Passphrase read from the Keychain."
else
    read -rsp "Encryption passphrase (hidden, paste and press Enter): " RAG_PASSPHRASE
    echo
fi
if [ -z "$RAG_PASSPHRASE" ]; then
    echo "No passphrase given. Nothing started."
    exit 1
fi
export RAG_PASSPHRASE

# ---- 5. start the container in the background --------------------------------
if [ "${1:-}" = "--build" ]; then
    docker compose up -d --build
else
    docker compose up -d
fi
unset RAG_PASSPHRASE

# ---- 6. wait for the web page, then open it -----------------------------------
if wait_for 180 "Waiting for the app" curl -sf "$APP_URL/"; then
    open "$APP_URL" 2>/dev/null || true
    echo "Running at $APP_URL"
    echo "Logs:  docker logs -f secure-doc-qa      Stop:  ./start.sh stop"
else
    echo; echo "The app did not answer in 3 minutes. Check:  docker logs secure-doc-qa"
    exit 1
fi
