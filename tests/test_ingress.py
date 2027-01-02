"""Inside Home Assistant: its proxy says who is there, and only its proxy may."""

import pytest
from starlette.testclient import TestClient

from fuffies.app import create_app

from .test_app import path  # noqa: F401

BASE = "/api/hassio_ingress/Abc-123_x"
WHO = {"X-Ingress-Path": BASE, "X-Remote-User-Display-Name": "Kim", "Sec-Fetch-Site": "same-origin"}


@pytest.fixture
def app(path, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setenv("FUFFIES_INGRESS", "1")
    return create_app(path, database=tmp_path / "db.sqlite")


def test_person_and_page_inside_home_assistant(app):
    with TestClient(app, client=("172.30.32.2", 1)) as client:
        me = client.get("/api/v1/me", headers=WHO).json()
        assert me["server"] == client.get("/api/v1/me", headers=WHO).json()["server"] != ""
        assert me | {"version": 0, "server": 0, "author": 0} == {
            "server": 0, "author": 0, "name": "Kim", "icon": None, "version": 0, "writes": True, "ingress": True}
        page = client.get("/plan", headers=WHO)
        assert f'data-base="{BASE}"' in page.text and f'src="{BASE}/s/' in page.text and "manifest" not in page.text
        assert "frame-ancestors 'self'" in page.headers["content-security-policy"]
        assert client.get("/api/v1/me", headers={"X-Ingress-Path": BASE}).status_code == 401


@pytest.mark.parametrize("address", ["172.30.32.3", "10.0.0.5", "127.0.0.1"])
def test_nobody_else_can_claim_to_be_home_assistant(app, address):
    with TestClient(app, client=(address, 1)) as client:
        assert client.get("/api/v1/me", headers=WHO).status_code == 401
        page = client.get("/", headers=WHO)
        assert "data-base" not in page.text and "frame-ancestors 'none'" in page.headers["content-security-policy"]


def test_a_strange_path_or_no_setting(app, monkeypatch):
    with TestClient(app, client=("172.30.32.2", 1)) as client:
        strange = WHO | {"X-Ingress-Path": '/api/hassio_ingress/x"><script>'}
        assert client.get("/api/v1/me", headers=strange).status_code == 401
        assert "<script>\"" not in client.get("/", headers=strange).text
        monkeypatch.delenv("FUFFIES_INGRESS")
        assert client.get("/api/v1/me", headers=WHO).status_code == 401
