from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.firmware import router
from app.core.config import Settings, get_settings


def test_firmware_browser(tmp_path):
    root = tmp_path / "firmware"
    project = root / "px4"
    project.mkdir(parents=True)
    (project / "main.cpp").write_text("int main();")
    (project / "notes.txt").write_text("hidden")
    (root / "alias").symlink_to(tmp_path)
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_settings] = lambda: Settings(FIRMWARE_CODE_DIR=root)
    client = TestClient(app)
    assert client.get("/firmware").json()["entries"] == [{"name": "px4", "size": None}]
    assert client.get("/firmware?path=px4").json()["entries"] == [{"name": "main.cpp", "size": 11}]
    assert client.get("/firmware?path=px4/main.cpp").json() == {"source": "int main();"}
    for path in ("../secret.c", "/etc/passwd", "alias", "px4/notes.txt", "missing.h"):
        assert client.get("/firmware", params={"path": path}).status_code in (400, 404)
