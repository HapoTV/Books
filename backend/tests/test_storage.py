import pytest

import storage


class FakeResponse:
    def __init__(self, content=b"", headers=None, body=None):
        self.content = content
        self.headers = headers or {}
        self.body = body or {}

    def raise_for_status(self):
        return None

    def json(self):
        return self.body


def _set_storage_env(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://project.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "test-service-role-key")
    monkeypatch.delenv("SUPABASE_STORAGE_BUCKET", raising=False)


def test_init_storage_requires_private_supabase_bucket(monkeypatch):
    _set_storage_env(monkeypatch)
    calls = []

    def get(url, headers, timeout):
        calls.append((url, headers, timeout))
        return FakeResponse(body={"public": False})

    monkeypatch.setattr(storage.requests, "get", get)

    assert storage.init_storage() == "Books_storage"
    assert calls == [(
        "https://project.supabase.co/storage/v1/bucket/Books_storage",
        {
            "apikey": "test-service-role-key",
            "Authorization": "Bearer test-service-role-key",
        },
        30,
    )]


def test_init_storage_rejects_public_bucket(monkeypatch):
    _set_storage_env(monkeypatch)
    monkeypatch.setattr(
        storage.requests,
        "get",
        lambda *args, **kwargs: FakeResponse(body={"public": True}),
    )

    with pytest.raises(RuntimeError, match="must be private"):
        storage.init_storage()


def test_storage_upload_and_download_keep_object_path_private(monkeypatch):
    _set_storage_env(monkeypatch)
    calls = []

    def post(url, headers, data, timeout):
        calls.append(("post", url, headers, data, timeout))
        return FakeResponse()

    def get(url, headers, timeout):
        calls.append(("get", url, headers, timeout))
        return FakeResponse(
            content=b"image-bytes",
            headers={"Content-Type": "image/png"},
        )

    monkeypatch.setattr(storage.requests, "post", post)
    monkeypatch.setattr(storage.requests, "get", get)

    path = "hapo-accounting/logos/entity id/logo.png"
    assert storage.put_object(
        path, b"image-bytes", "image/png"
    ) == {"path": path}
    assert storage.get_object(path) == (b"image-bytes", "image/png")
    assert calls[0][1] == (
        "https://project.supabase.co/storage/v1/object/Books_storage/"
        "hapo-accounting/logos/entity%20id/logo.png"
    )
    assert calls[0][2]["x-upsert"] == "true"
    assert calls[1][1] == calls[0][1]
    assert all(
        call[2]["Authorization"] == "Bearer test-service-role-key"
        for call in calls
    )


@pytest.mark.parametrize(
    "path", ["", "../logo.png", "a/../logo.png", "a\\logo.png"]
)
def test_storage_rejects_invalid_object_paths(monkeypatch, path):
    _set_storage_env(monkeypatch)

    with pytest.raises(ValueError, match="Invalid storage object path"):
        storage.put_object(path, b"data", "application/octet-stream")
