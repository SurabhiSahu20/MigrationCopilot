#!/bin/sh
set -eu

cd "$(dirname "$0")/.."
repo_dir=$(pwd)
log_dir=$(mktemp -d "${TMPDIR:-/tmp}/migration-copilot.XXXXXX")

python3 -m venv venv
venv/bin/python -m pip install -r backend/requirements.txt
npm --prefix frontend ci

venv/bin/python - <<'PY'
import os
from pathlib import Path
from secrets import token_urlsafe
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

path = Path(".env")
if not path.exists():
    contents = Path(".env.example").read_text()
    signer = Ed25519PrivateKey.generate()
    values = {
        "SESSION_SECRET_KEY": token_urlsafe(32),
        "REPORT_SIGNING_KEY": signer.private_bytes_raw().hex(),
        "REPORT_VERIFY_KEY": signer.public_key().public_bytes_raw().hex(),
        "EXPORT_ENCRYPTION_KEY": Fernet.generate_key().decode(),
        **{f"DEMO_{role}_PASSWORD": token_urlsafe(24) for role in ("ADMIN", "CONTROLLER", "SPECIALIST", "VIEWER")},
    }
    for name, value in values.items():
        contents = contents.replace(f"{name}=\n", f"{name}={value}\n")
    contents = contents.replace("DEMO_MODE=false", "DEMO_MODE=true")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as config:
        config.write(contents)
    print("Created private keys and unique demo passwords in .env.")
PY

(
    cd backend
    ../venv/bin/python - <<'PY'
from dotenv import load_dotenv

load_dotenv("../.env")
from app.config import configured_key, settings
from app.services.export_crypto import export_cipher, signing_key

try:
    configured_key("SESSION_SECRET_KEY")
    signing_key(configured_key("REPORT_SIGNING_KEY"))
    export_cipher(settings.EXPORT_ENCRYPTION_KEY)
except ValueError as error:
    raise SystemExit(str(error))
PY
    if [ ! -f synthetic_exports/ground_truth_manifest.json ]; then
        ../venv/bin/python -m app.synthetic.generator
    fi
)

api_pid=
ui_pid=
stop_servers() {
    if [ -n "$api_pid" ]; then kill "$api_pid" 2>/dev/null || true; fi
    if [ -n "$ui_pid" ]; then kill "$ui_pid" 2>/dev/null || true; fi
}
trap stop_servers EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

(
    cd "$repo_dir/backend"
    exec ../venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --env-file ../.env
) >"$log_dir/api.log" 2>&1 &
api_pid=$!

(
    cd "$repo_dir/frontend"
    export VITE_API_BASE_URL="${VITE_API_BASE_URL:-http://127.0.0.1:8000}"
    exec node node_modules/vite/bin/vite.js --host 127.0.0.1 --port 5173 --strictPort
) >"$log_dir/ui.log" 2>&1 &
ui_pid=$!

printf '%s\n' "Starting services. Logs: $log_dir"
venv/bin/python - "$api_pid" "$ui_pid" <<'PYTHON'
import os
import sys
import time
from urllib.error import URLError
from urllib.request import urlopen

addresses = ("http://127.0.0.1:8000/health", "http://127.0.0.1:5173/")
deadline = time.monotonic() + 45
while time.monotonic() < deadline:
    try:
        for process_id in sys.argv[1:]:
            os.kill(int(process_id), 0)
    except ProcessLookupError:
        raise SystemExit("A server exited during startup. Check the logs above.")
    try:
        for address in addresses:
            with urlopen(address, timeout=1):
                pass
        break
    except (URLError, TimeoutError):
        time.sleep(0.5)
else:
    raise SystemExit("The services did not become reachable. Check the logs above.")
PYTHON
printf '%s\n' "Open http://127.0.0.1:5173. API: http://127.0.0.1:8000." "Press Ctrl-C to stop both servers."
while kill -0 "$api_pid" 2>/dev/null && kill -0 "$ui_pid" 2>/dev/null; do
    sleep 1
done
printf '%s\n' "A server stopped. See $log_dir." >&2
exit 1
