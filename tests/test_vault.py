import httpx
import pytest

from fuffies.runner import value_of
from fuffies.sources import Failed
from fuffies.vault import Entry, Locked, Vault


def vault(answer):
    asked = []

    def serve(request):
        asked.append((request.url.raw_path.decode(), request.headers.get("x-rbw-account")))
        if isinstance(answer, Exception):
            raise answer
        return answer
    return Vault("https://vault.invalid/", "ca", "cert", "key", "home", transport=httpx.MockTransport(serve)), asked


def test_a_login_from_the_vault():
    user, password = value_of({"rbw": "a1", "field": "username"}), value_of({"rbw": "a1"})
    config = {"bank": "paypal", "user": user, "password": password}
    assert config["password"] == Entry("a1", "password")
    there, asked = vault(httpx.Response(200, json={"field": "x", "value": "hunter2", "sensitive": True}))
    assert there.fill(config) == {"bank": "paypal", "user": "hunter2", "password": "hunter2"}
    assert asked == [("/v1/items/a1/fields/username", "home"), ("/v1/items/a1/fields/password", "home")]
    assert isinstance(config["password"], Entry)  # what was read stays with the run


def test_a_code_is_read_when_the_bank_asks():
    there, asked = vault(httpx.Response(200, json={"value": "123456"}))
    config = there.fill({"password": Entry("a1"), "code": value_of({"rbw": "a1", "field": "totp"})})
    assert len(asked) == 1
    assert config["code"]() == "123456" and asked[1][0].endswith("/fields/totp")


def test_without_a_login_the_vault_is_not_asked():
    there, asked = vault(httpx.Response(500))
    assert there.fill({"a": "b"}) == {"a": "b"} and not asked


@pytest.mark.parametrize(("answer", "error", "text"), [
    (httpx.Response(423, json={"code": "vault_locked"}), Locked, "is locked"),
    (httpx.ConnectError("https://vault.invalid secret"), Locked, "is not responding"),
    (httpx.Response(429), Locked, r"error \(429\)"),
    (httpx.Response(403), Failed, "Check the policy"),
    (httpx.Response(200, json={"value": None}), Failed, "has no “password”"),
    (httpx.Response(200, text="?"), Failed, "has no “password”")])
def test_a_vault_that_does_not_answer(answer, error, text):
    there, _ = vault(answer)
    with pytest.raises(Failed, match=text) as caught:
        there.fill({"password": Entry("a1")})
    assert type(caught.value) is error and "invalid" not in str(caught.value)


def test_a_missing_certificate(tmp_path):
    with pytest.raises(Failed, match="certificate"):
        Vault("https://vault.invalid", *[{"file": str(tmp_path / "none")}] * 3).fill({"password": Entry("a1")})
