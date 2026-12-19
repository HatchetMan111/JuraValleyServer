import os
import pathlib
import tempfile

import pytest

_TMP = tempfile.mkdtemp(prefix="juravalley-test-")
os.environ["JURAVALLEY_DATA_DIR"] = _TMP
os.environ["JURAVALLEY_WEB_DIR"] = str(
    pathlib.Path(__file__).resolve().parent.parent / "web" / "dist"
)
os.environ["JURAVALLEY_KOSIT_DIR"] = str(pathlib.Path(_TMP) / "kosit")
os.environ["JURAVALLEY_GETTSIM_PY"] = str(pathlib.Path(_TMP) / "no-gettsim" / "bin" / "python")
os.environ["JURAVALLEY_PUBLIC_HOST"] = "10.0.0.5"
for _key in (
    "OPENROUTER_API_KEY", "OLLAMA_URL", "OLDP_API_TOKEN", "GITHUB_TOKEN",
    "OPENROUTER_MODEL", "OLLAMA_MODEL",
):
    os.environ.pop(_key, None)

from app import config, db  # noqa: E402
from app.main import app  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


@pytest.fixture(autouse=True)
def clean_db():
    db.init_db()
    for table in (
        "settings", "reports", "chat_sessions", "chat_messages",
        "module_state", "law_toc", "cache",
    ):
        db.execute(f"DELETE FROM {table}")
    yield


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client
