import asyncio
import base64
import sys
import types
from types import SimpleNamespace

import pytest

import ai_service


class FakeResponses:
    def __init__(self, output_text='{"ok": true}'):
        self.output_text = output_text
        self.request = None

    async def create(self, **request):
        self.request = request
        return SimpleNamespace(output_text=self.output_text)


class FakeOpenAIClient:
    def __init__(self, api_key, output_text='{"ok": true}'):
        self.api_key = api_key
        self.responses = FakeResponses(output_text)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return False


def install_fake_client(monkeypatch, output_text='{"ok": true}'):
    clients = []

    def create_client(*, api_key):
        client = FakeOpenAIClient(api_key, output_text)
        clients.append(client)
        return client

    monkeypatch.setattr(ai_service, "AsyncOpenAI", create_client)
    return clients


def test_generate_text_sends_pdf_and_json_mode(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("OPENAI_MODEL", "test-model")
    clients = install_fake_client(monkeypatch)

    result = asyncio.run(ai_service.generate_text(
        "extract it",
        "return json",
        file_data=b"%PDF-test",
        file_name=r"C:\uploads\invoice.pdf",
        mime_type="application/pdf",
    ))

    request = clients[0].responses.request
    assert result == '{"ok": true}'
    assert request["model"] == "test-model"
    assert request["instructions"] == "return json"
    assert request["text"] == {"format": {"type": "json_object"}}
    assert "JSON" in request["input"][0]["content"][1]["text"]
    file_input = request["input"][0]["content"][0]
    assert file_input["type"] == "input_file"
    assert file_input["filename"] == "invoice.pdf"
    expected_file_data = (
        "data:application/pdf;base64,"
        + base64.b64encode(b"%PDF-test").decode("ascii")
    )
    assert file_input["file_data"] == expected_file_data


def test_generate_text_sends_image_without_json_mode(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    clients = install_fake_client(monkeypatch)
    image = b"png-data"

    asyncio.run(ai_service.generate_text(
        "describe it",
        "be concise",
        file_data=image,
        file_name="receipt.png",
        mime_type="image/png",
        json_mode=False,
    ))

    request = clients[0].responses.request
    image_input = request["input"][0]["content"][0]
    assert image_input["type"] == "input_image"
    assert image_input["image_url"] == (
        "data:image/png;base64," + base64.b64encode(image).decode("ascii")
    )
    assert "text" not in request


def test_heic_image_is_converted_to_jpeg(monkeypatch):
    converted = {}

    class FakeImage:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def convert(self, mode):
            converted["mode"] = mode
            return self

        def save(self, output, format, quality):
            converted["format"] = format
            converted["quality"] = quality
            output.write(b"jpeg-data")

    pil = types.ModuleType("PIL")
    pil.Image = SimpleNamespace(open=lambda _: FakeImage())
    pillow_heif = types.ModuleType("pillow_heif")
    pillow_heif.register_heif_opener = lambda: None
    monkeypatch.setitem(sys.modules, "PIL", pil)
    monkeypatch.setitem(sys.modules, "pillow_heif", pillow_heif)

    image_input = ai_service._image_input(
        b"heic-data", "image/heic", "receipt.heic"
    )

    assert converted == {"mode": "RGB", "format": "JPEG", "quality": 92}
    assert image_input["image_url"] == (
        "data:image/jpeg;base64,"
        + base64.b64encode(b"jpeg-data").decode("ascii")
    )


def test_generate_text_requires_api_key(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    with pytest.raises(RuntimeError, match="OPENAI_API_KEY"):
        asyncio.run(ai_service.generate_text("prompt", "instructions"))


def test_generate_text_rejects_empty_provider_output(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    install_fake_client(monkeypatch, output_text=" ")

    with pytest.raises(RuntimeError, match="no text output"):
        asyncio.run(ai_service.generate_text("prompt", "instructions"))
