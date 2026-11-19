from fastapi.testclient import TestClient

import server


def test_public_registration_endpoint_is_disabled():
    response = TestClient(server.app).post(
        "/api/auth/register",
        json={
            "email": "new-user@example.com",
            "password": "a-strong-password",
            "full_name": "New User",
        },
    )

    assert response.status_code == 403
    assert response.json()["detail"] == (
        "Public registration is disabled. Ask a Super Admin for an invitation."
    )
