import re

from fastapi.testclient import TestClient

from lead_radar.config import Settings
from lead_radar.web.server import create_app


def test_login_and_pages(tmp_path):
    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path}/t.db", admin_password="pw", secret_key="k")
    with TestClient(create_app(settings)) as client:
        assert client.get("/", follow_redirects=False).status_code == 303
        assert "Неверный" in client.post("/login", data={"password": "nope"}).text
        r = client.post("/login", data={"password": "pw"})
        assert r.status_code == 200 and "Найдено" in r.text
        page = client.get("/sources").text
        csrf = re.search(r'name="csrf" value="([^"]+)"', page).group(1)
        client.post("/sources", data={"csrf": csrf, "kind": "telegram", "address": "https://t.me/test_chan"})
        assert "test_chan" in client.get("/sources").text
        assert client.post("/sources", data={"csrf": "bad", "kind": "telegram", "address": "x"}).status_code == 400
        assert client.get("/stats").status_code == 200
