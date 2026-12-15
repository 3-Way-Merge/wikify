def test_health_without_local_token(client, settings):
    settings.WIKIFY_LOCAL_TOKEN = ""
    response = client.get("/api/health/")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_local_token_required_when_configured(client, settings):
    settings.WIKIFY_LOCAL_TOKEN = "t"
    assert client.get("/api/health/").status_code == 401
    assert client.get("/api/health/", HTTP_X_WIKIFY_LOCAL_TOKEN="wrong").status_code == 401
    response = client.get("/api/health/", HTTP_X_WIKIFY_LOCAL_TOKEN="t")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_local_token_error_omits_token_value(client, settings):
    settings.WIKIFY_LOCAL_TOKEN = "secret-local-token"
    response = client.get("/api/health/")
    assert response.status_code == 401
    body = response.json()
    assert body == {
        "error_code": "UNAUTHORIZED",
        "message": "유효한 로컬 토큰이 필요합니다.",
        "detail": {},
    }
    assert "secret-local-token" not in response.content.decode()
