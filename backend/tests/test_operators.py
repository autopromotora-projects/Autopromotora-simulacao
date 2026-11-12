import pytest

from core.models import PartnerCredential

pytestmark = pytest.mark.django_db
CPF = "529.982.247-25"


def post(client, path, body, **headers):
    return client.post(f"/api/{path}/", body, content_type="application/json",
                       HTTP_X_INTERNAL_API_KEY="test-api-key", **headers)


def test_requires_internal_api_key(client):
    response = client.get("/api/partners/?product=clt")
    assert response.status_code == 401
    assert response.json() == {"error": {"code": "UNAUTHORIZED", "message": "Chave de API interna ausente ou inválida."}}
    assert client.get("/api/partners/", HTTP_X_INTERNAL_API_KEY="errada").status_code == 401


def test_first_access_login_and_lockout(client):
    assert post(client, "auth/login", {"cpf": CPF, "password": "senha-boa"}).json()["error"]["code"] == "OPERATOR_NOT_FOUND"
    assert post(client, "auth/login", {"cpf": CPF, "password": "curta", "create": True}).status_code == 400
    assert post(client, "auth/login", {"cpf": CPF, "password": "senha-boa", "create": True}).json()["session"]
    assert post(client, "auth/login", {"cpf": CPF, "password": "senha-boa"}).json()["session"]
    for _ in range(5):
        assert post(client, "auth/login", {"cpf": CPF, "password": "errada"}).json()["error"]["code"] == "INVALID_LOGIN"
    blocked = post(client, "auth/login", {"cpf": CPF, "password": "senha-boa"}).json()["error"]["message"]
    assert blocked.startswith("Muitas tentativas")


def test_connect_bank_saves_encrypted_login(api, v8_fake):
    me = api.get("/api/auth/me/").json()
    assert me["cpf_masked"] != "52998224725"
    [v8] = me["partners"]
    assert v8["connected"] is False and [f["name"] for f in v8["login_fields"]] == ["client_id"]

    body = {"login": "ops@x.com", "senha": "segredo-v8", "client_id": "cid"}
    assert api.post("/api/auth/partners/v8/", body, content_type="application/json").status_code == 200
    assert "segredo-v8" not in PartnerCredential.objects.get(partner="v8").secret
    assert api.get("/api/auth/me/").json()["partners"][0]["connected"] is True
    assert [p["slug"] for p in api.get("/api/partners/?product=clt").json()] == ["v8"]
    assert api.post("/api/auth/partners/v8/test/", content_type="application/json").status_code == 200


def test_me_and_bank_login_require_operator(client):
    assert client.get("/api/auth/me/", HTTP_X_INTERNAL_API_KEY="test-api-key").json()["error"]["code"] == "NOT_LOGGED_IN"
    assert post(client, "auth/partners/v8", {"login": "a", "senha": "b"}).status_code == 401


def test_third_party_api_client_key_lifecycle(client):
    from io import StringIO

    from django.core.management import call_command

    def run(*args):
        out = StringIO()
        call_command("api_clients", *args, stdout=out)
        return out.getvalue().strip().splitlines()[-1]

    def status(key):  # /auth/login/ só exige a API key: 400 = passou da autenticação
        return client.post("/api/auth/login/", {}, content_type="application/json",
                           HTTP_X_INTERNAL_API_KEY=key).status_code

    key = run("create", "acme")
    assert key.startswith("sk_") and status(key) == 400
    new = run("rotate", "acme")
    assert status(key) == 401 and status(new) == 400
    run("revoke", "acme")
    assert status(new) == 401
    assert status("test-api-key") == 400  # a INTERNAL_API_KEY do frontend continua valendo


def test_api_client_rate_limit(client, monkeypatch):
    from rest_framework.throttling import SimpleRateThrottle

    from core.api.auth import hash_key
    from core.models import ApiClient

    monkeypatch.setattr(SimpleRateThrottle, "THROTTLE_RATES", {"api_client": "2/min"})  # o DRF lê na importação

    ApiClient.objects.create(name="acme", key_hash=hash_key("sk_acme"))

    def login(key):
        return client.post("/api/auth/login/", {}, content_type="application/json", HTTP_X_INTERNAL_API_KEY=key)

    assert [login("sk_acme").status_code for _ in range(2)] == [400, 400]
    blocked = login("sk_acme")
    assert blocked.status_code == 429 and blocked.json()["error"]["code"] == "RATE_LIMITED"
    assert int(blocked["Retry-After"]) >= 1
    assert all(login("test-api-key").status_code == 400 for _ in range(3))  # frontend sem limite
