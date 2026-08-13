#!/bin/bash
set -e
cd "$(dirname "$0")"

# Remove macOS quarantine from files in this local project when possible.
xattr -dr com.apple.quarantine . 2>/dev/null || true

if [ ! -d .venv ]; then
  python3 -m venv .venv
  .venv/bin/python -m pip install --upgrade pip
  .venv/bin/pip install -r requirements.txt
fi

# Find a free local port so an older Research Intelligence server cannot hijack the browser.
PORT=$(.venv/bin/python - <<'PY'
import socket
for port in range(8765, 8866):
    s=socket.socket()
    try:
        s.bind(("127.0.0.1", port))
        print(port)
        s.close()
        break
    except OSError:
        s.close()
PY
)

echo ""
echo "Research Intelligence v1.8"
echo "Opening http://127.0.0.1:$PORT"
echo ""

(sleep 2; open "http://127.0.0.1:$PORT") &
exec .venv/bin/uvicorn app:app --host 127.0.0.1 --port "$PORT"
