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
