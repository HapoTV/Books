"""Direct OpenAI Responses API client for backend AI features."""

import base64
import os
from io import BytesIO
from pathlib import Path

from openai import AsyncOpenAI

DEFAULT_MODEL = "gpt-6.2-sol"


def _image_input(file_data: bytes, mime_type: str, file_name: str) -> dict:
    if mime_type in {"image/heic", "image/heif"}:
        try:
            from PIL import Image
            from pillow_heif import register_heif_opener
        except ImportError as exc:
            raise RuntimeError(
                "HEIC receipt support requires pillow-heif."
            ) from exc

        register_heif_opener()
        with Image.open(BytesIO(file_data)) as image:
            output = BytesIO()
            image.convert("RGB").save(output, format="JPEG", quality=92)
        file_data = output.getvalue()
        mime_type = "image/jpeg"
        file_name = str(Path(file_name).with_suffix(".jpg"))

    if mime_type == "image/jpg":
        mime_type = "image/jpeg"
    if mime_type not in {"image/jpeg", "image/png", "image/webp", "image/gif"}:
        raise ValueError(
            f"Unsupported image type for AI extraction: {mime_type}"
        )

    encoded = base64.b64encode(file_data).decode("ascii")
    return {
        "type": "input_image",
        "image_url": f"data:{mime_type};base64,{encoded}",
        "detail": "high",
    }


def _file_input(file_data: bytes, file_name: str, mime_type: str) -> dict:
    safe_name = Path(file_name or "document.pdf").name
    if mime_type == "application/pdf":
        encoded = base64.b64encode(file_data).decode("ascii")
        return {
            "type": "input_file",
            "filename": safe_name,
            "file_data": f"data:application/pdf;base64,{encoded}",
        }
    if mime_type.startswith("image/"):
        return _image_input(file_data, mime_type, safe_name)
    raise ValueError(f"Unsupported AI attachment type: {mime_type}")


async def generate_text(
    prompt: str,
    system_prompt: str,
    *,
    file_data: bytes | None = None,
    file_name: str = "document.pdf",
    mime_type: str | None = None,
    json_mode: bool = True,
) -> str:
    api_key = (os.environ.get("OPENAI_API_KEY") or "").strip()
    if not api_key:
        raise RuntimeError(
            "AI features require OPENAI_API_KEY in the backend environment."
        )
    model = (os.environ.get("OPENAI_MODEL") or DEFAULT_MODEL).strip()
    if not model:
        raise RuntimeError("OPENAI_MODEL must not be empty.")

    content = []
    if file_data is not None:
        if not mime_type:
            raise ValueError(
                "mime_type is required when sending an AI attachment."
            )
        content.append(_file_input(file_data, file_name, mime_type))
    if json_mode and "json" not in prompt.lower():
        prompt = f"Return a valid JSON response.\n{prompt}"
    content.append({"type": "input_text", "text": prompt})

    request = {
        "model": model,
        "instructions": system_prompt,
        "input": [{"role": "user", "content": content}],
        "max_output_tokens": 32768,
    }
    if json_mode:
        request["text"] = {"format": {"type": "json_object"}}

    async with AsyncOpenAI(api_key=api_key) as client:
        response = await client.responses.create(**request)
    output = response.output_text
    if not output or not output.strip():
        raise RuntimeError(
            "OpenAI returned no text output."
        )
    return output
