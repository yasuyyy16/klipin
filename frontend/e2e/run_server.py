"""Server Klipin + Worker dalam satu proses sementara untuk tes E2E Playwright (T-057)."""

import atexit
import os
import shutil
import tempfile
import threading
from pathlib import Path

TEMP_HOME = Path(tempfile.mkdtemp(prefix="klipin_e2e_"))
PORT = int(os.environ.get("KLIPIN_E2E_PORT", "8781"))

os.environ["KLIPIN_HOME"] = str(TEMP_HOME)
os.environ["KLIPIN_PORT"] = str(PORT)
os.environ["KLIPIN_HOST"] = "127.0.0.1"
os.environ["KLIPIN_PROVIDERS"] = "fake"
os.environ["TRANSCRIBER_API_KEY"] = "e2e-transcriber-key"
os.environ["LLM_API_KEY"] = "e2e-llm-key"
# Kredensial aplikasi palsu: FakePublisher melayani OAuth & unggah otomatis (FR-019, FR-020).
for _key in ("GOOGLE_OAUTH_CLIENT_ID", "GOOGLE_OAUTH_CLIENT_SECRET", "TIKTOK_CLIENT_KEY",
             "TIKTOK_CLIENT_SECRET", "META_APP_ID", "META_APP_SECRET"):
    os.environ[_key] = f"e2e-{_key.lower()}"
os.environ["KLIPIN_OAUTH_REDIRECT_BASE"] = f"http://127.0.0.1:{PORT}"

import keyring
import uvicorn
from keyring.backend import KeyringBackend
from keyring.errors import PasswordDeleteError

from klipin import automation
from klipin.api.app import DIST_DIR, create_app
from klipin.config import get_config
from klipin.db.backup import prepare_database
from klipin.db.session import get_engine
from klipin.logging import setup_logging
from klipin.media import fake as fake_media
from klipin.worker import loop as worker_loop


class _MemoryKeyring(KeyringBackend):
    """Keyring in-memory agar tes E2E tidak menyentuh Credential Manager/Keychain OS."""

    priority = 1

    def __init__(self) -> None:
        super().__init__()
        self._store: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, username: str) -> str | None:
        return self._store.get((service, username))

    def set_password(self, service: str, username: str, password: str) -> None:
        self._store[(service, username)] = password

    def delete_password(self, service: str, username: str) -> None:
        if (service, username) not in self._store:
            raise PasswordDeleteError(username)
        del self._store[(service, username)]


def main() -> None:
    atexit.register(lambda: shutil.rmtree(TEMP_HOME, ignore_errors=True))
    keyring.set_keyring(_MemoryKeyring())
    fake_media.STEP_S = 0.0

    get_config.cache_clear()
    cfg = get_config()
    setup_logging(cfg, "e2e")
    engine = get_engine()
    prepare_database(engine, cfg.klipin_home)

    worker = worker_loop.Worker(engine)
    stop_evt = threading.Event()

    def _run_worker() -> None:
        while not stop_evt.is_set():
            worker.tick()
            stop_evt.wait(0.15)

    worker_thread = threading.Thread(target=_run_worker, daemon=True)
    worker_thread.start()
    automation.TICK_S = 0.3
    threading.Thread(target=automation.loop, args=(engine, stop_evt), daemon=True).start()

    app = create_app(port=PORT, dist_dir=Path(os.environ.get("KLIPIN_E2E_DIST", DIST_DIR)))
    try:
        uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
    finally:
        stop_evt.set()
        engine.dispose()
        shutil.rmtree(TEMP_HOME, ignore_errors=True)


if __name__ == "__main__":
    main()
