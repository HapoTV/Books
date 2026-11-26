"""Private Supabase Storage helpers for logos and uploaded documents."""

import os
from urllib.parse import quote

import requests

APP_NAME = "hapo-accounting"
DEFAULT_BUCKET = "Books_storage"


def _settings():
    project_url = (os.environ.get("SUPABASE_URL") or "").strip().rstrip("/")
    service_key = (os.environ.get("SUPABASE_SERVICE_ROLE_KEY") or "").strip()
    bucket = (
        os.environ.get("SUPABASE_STORAGE_BUCKET") or DEFAULT_BUCKET
    ).strip()
    if not project_url or not service_key or not bucket:
        raise RuntimeError(
            "Supabase Storage is not configured. Set SUPABASE_URL and "
            "SUPABASE_SERVICE_ROLE_KEY; SUPABASE_STORAGE_BUCKET defaults to "
            f"{DEFAULT_BUCKET}."
        )
    if not project_url.startswith(
        ("https://", "http://")
    ):
        raise RuntimeError("SUPABASE_URL must be an HTTP(S) URL.")
    return project_url, service_key, bucket


def _auth_headers(service_key: str) -> dict:
    return {
        "apikey": service_key,
        "Authorization": f"Bearer {service_key}",
    }


def _object_url(path: str) -> str:
    project_url, _, bucket = _settings()
    if not isinstance(path, str) or not path or "\\" in path:
        raise ValueError("Invalid storage object path.")
    parts = path.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ValueError("Invalid storage object path.")
    return (
        f"{project_url}/storage/v1/object/{quote(bucket, safe='')}/"
        f"{quote(path, safe='/')}"
    )


def init_storage() -> str:
    project_url, service_key, bucket = _settings()
    response = requests.get(
        f"{project_url}/storage/v1/bucket/{quote(bucket, safe='')}",
        headers=_auth_headers(service_key),
        timeout=30,
    )
    response.raise_for_status()
    if response.json().get("public") is not False:
        raise RuntimeError(
            f"Supabase Storage bucket {bucket!r} must be private."
        )
    return bucket


def put_object(path: str, data: bytes, content_type: str) -> dict:
    _, service_key, _ = _settings()
    response = requests.post(
        _object_url(path),
        headers={
            **_auth_headers(service_key),
            "Content-Type": content_type,
            "x-upsert": "true",
        },
        data=data,
        timeout=120,
    )
    response.raise_for_status()
    return {"path": path}


def get_object(path: str):
    _, service_key, _ = _settings()
    response = requests.get(
        _object_url(path),
        headers=_auth_headers(service_key),
        timeout=60,
    )
    response.raise_for_status()
    content_type = response.headers.get(
        "Content-Type", "application/octet-stream"
    )
    return response.content, content_type
