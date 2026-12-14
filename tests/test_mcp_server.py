import base64
import io
import json
from types import SimpleNamespace

import httpx
import mcp_server
import pytest
from fastmcp import Client
from mcp.client.extension import ClientExtension
from PIL import Image


class AppsClientExtension(ClientExtension):
    identifier = mcp_server.UI_EXTENSION_ID

    def settings(self):
        return {"mimeTypes": ["text/html;profile=mcp-app"]}


def image_bytes(size=(900, 1200), image_format="PNG"):
    image = Image.new("RGBA", size, (20, 40, 60, 128))
    output = io.BytesIO()
    image.save(output, format=image_format)
    return output.getvalue()


class MockBlobClient:
    def __init__(self, data):
        self.data = data

    async def download_blob(self):
        return SimpleNamespace(readall=lambda: self._readall())

    async def _readall(self):
        return self.data


class MockBlobServiceClient:
    def __init__(self, data):
        self.data = data
        self.requested_blobs = []

    def get_blob_client(self, *, container, blob):
        self.requested_blobs.append((container, blob))
        return MockBlobClient(self.data)


def set_up_mai(monkeypatch, handler):
    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(
        mcp_server,
        "_create_http_client",
        lambda: httpx.AsyncClient(transport=transport, timeout=300),
    )
    monkeypatch.setattr(
        mcp_server,
        "get_credential",
        lambda: SimpleNamespace(
            get_token=lambda scope: SimpleNamespace(token="mock-token")
        ),
    )
    monkeypatch.setenv("AZURE_MAI_ENDPOINT", "https://mai.example.test")
    monkeypatch.setenv("AZURE_MAI_IMAGE_DEPLOYMENT", "MAI-Image-2.7")
    monkeypatch.setenv("RUNNING_IN_PRODUCTION", "1")


@pytest.mark.asyncio
async def test_display_image_files_keeps_image_bytes_out_of_content(monkeypatch):
    png = image_bytes((300, 200))
    monkeypatch.setattr(
        mcp_server, "get_blob_service_client", lambda: MockBlobServiceClient(png)
    )

    result = await mcp_server.display_image_files(
        ["tops/shirt.png"], descriptions=["A blue shirt"]
    )

    assert [block.type for block in result.content] == ["text"]
    assert result.content[0].text == "Retrieved 1 image: tops/shirt.png (A blue shirt)."
    assert result.structured_content["images"][0]["width"] == 300
    assert result.meta["imageData"] == [base64.b64encode(png).decode()]


@pytest.mark.asyncio
async def test_image_search_returns_results_as_json_text_without_structured_content(
    monkeypatch,
):
    class MockResults:
        def __aiter__(self):
            async def gen():
                yield {
                    "metadata_storage_path": "https://acct.blob.core.windows.net/closet/tops/shirt.png",
                    "verbalized_image": "A blue shirt",
                }

            return gen()

    async def search(**_kwargs):
        return MockResults()

    monkeypatch.setattr(
        mcp_server, "get_search_client", lambda: SimpleNamespace(search=search)
    )
    monkeypatch.setattr(
        mcp_server,
        "get_blob_service_client",
        lambda: MockBlobServiceClient(image_bytes((300, 200))),
    )

    result = await mcp_server.image_search("blue shirt")

    assert [block.type for block in result.content] == ["text", "image"]
    assert json.loads(result.content[0].text) == {
        "query": "blue shirt",
        "results": [
            {
                "filename": "tops/shirt.png",
                "display_name": "shirt.png",
                "description": "A blue shirt",
            }
        ],
    }
    assert result.structured_content is None


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["2026-07-28", "legacy"])
async def test_generate_image_advertises_readable_mcp_app(mode):
    async with Client(mcp_server.mcp, mode=mode) as client:
        assert client.protocol_version == (
            "2025-11-25" if mode == "legacy" else "2026-07-28"
        )
        tool = next(t for t in await client.list_tools() if t.name == "generate_image")
        assert "ctx" not in tool.input_schema["properties"]
        (resource,) = await client.read_resource(tool.meta["ui"]["resourceUri"])
        assert resource.mime_type == "text/html;profile=mcp-app"
        assert 'app.addEventListener("toolresult"' in resource.text


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["2026-07-28", "legacy"])
@pytest.mark.parametrize("supports_apps", [False, True])
async def test_generate_image_uses_declared_client_capabilities(
    monkeypatch, mode, supports_apps
):
    output_png = image_bytes((80, 60))

    def handler(_request):
        return httpx.Response(
            200, json={"data": [{"b64_json": base64.b64encode(output_png).decode()}]}
        )

    set_up_mai(monkeypatch, handler)
    async with Client(
        mcp_server.mcp,
        mode=mode,
        extensions=[AppsClientExtension()] if supports_apps else [],
    ) as client:
        result = await client.call_tool("generate_image", {"prompt": "A blue jacket"})

    assert [block.type for block in result.content] == (
        ["text", "image"] if supports_apps else ["image"]
    )
    assert "imageData" not in result.structured_content
    assert ("imageData" in (result.meta or {})) == supports_apps
    assert result.structured_content["output_size"] == {"width": 80, "height": 60}


@pytest.mark.asyncio
@pytest.mark.parametrize("supports_apps", [False, True])
async def test_generate_image_calls_generations_without_references(
    monkeypatch, supports_apps
):
    output_png = image_bytes((1200, 900))

    async def handler(request):
        assert request.url.path.endswith("/images/generations")
        assert request.headers["authorization"] == "Bearer mock-token"
        payload = json.loads(await request.aread())
        assert payload == {
            "model": "MAI-Image-2.7",
            "prompt": "A blue jacket",
            "width": 1024,
            "background": "transparent",
        }
        return httpx.Response(
            200,
            json={
                "data": [{"b64_json": base64.b64encode(output_png).decode()}],
                "usage": {"num_output_tokens": 10},
            },
        )

    set_up_mai(monkeypatch, handler)
    checked_extensions = []
    context = SimpleNamespace(
        client_supports_extension=lambda extension_id: (
            checked_extensions.append(extension_id) or supports_apps
        )
    )
    result = await mcp_server.generate_image(
        "A blue jacket",
        width=1024,
        transparent_background=True,
        ctx=context,
    )

    assert result.structured_content["reference_images"] == []
    assert result.structured_content["output_size"] == {"width": 1200, "height": 900}
    assert result.structured_content["inline_size"] == {"width": 1024, "height": 768}
    assert result.structured_content["usage"] == {"num_output_tokens": 10}
    assert checked_extensions == [mcp_server.UI_EXTENSION_ID]
    if supports_apps:
        assert [block.type for block in result.content] == ["text", "image"]
        thumbnail = base64.b64decode(result.content[1].data)
        assert Image.open(io.BytesIO(thumbnail)).size == (256, 192)
        assert "imageData" not in result.structured_content
        assert result.meta == {
            "imageData": [
                base64.b64encode(
                    mcp_server.prepare_generated_image(output_png)[0]
                ).decode()
            ]
        }
    else:
        assert len(result.content) == 1
        assert result.content[0].mime_type == "image/png"
        assert result.meta is None


@pytest.mark.asyncio
async def test_generate_image_calls_edits_with_blob_references(monkeypatch):
    output_png = image_bytes((900, 1200))
    blob_service = MockBlobServiceClient(image_bytes((1800, 2400), "WEBP"))
    monkeypatch.setattr(mcp_server, "get_blob_service_client", lambda: blob_service)
    monkeypatch.setattr(mcp_server, "image_container", lambda: "closet-images")

    async def handler(request):
        assert request.url.path.endswith("/images/edits")
        assert request.headers["content-type"].startswith("multipart/form-data")
        body = await request.aread()
        assert body.index(b'filename="IMG_1.webp"') < body.index(
            b'filename="IMG_2.webp"'
        )
        assert b"image/jpeg" in body
        assert b'name="prompt"' in body and b"Change the background" in body
        return httpx.Response(
            200,
            json={"data": [{"b64_json": base64.b64encode(output_png).decode()}]},
        )

    set_up_mai(monkeypatch, handler)
    result = await mcp_server.generate_image(
        "Change the background", reference_images=["tops/IMG_1.webp", "IMG_2.webp"]
    )

    assert blob_service.requested_blobs == [
        ("closet-images", "tops/IMG_1.webp"),
        ("closet-images", "IMG_2.webp"),
    ]
    assert result.structured_content["reference_images"] == [
        "tops/IMG_1.webp",
        "IMG_2.webp",
    ]
    assert len(result.content) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "references",
    [
        ["https://example.test/image.png"],
        ["tops/shirt.png", "https://example.test/image.png?sig=private"],
        ["//example.test/image.png"],
        ["http://example.test/image.png"],
        ["https://user:pass@example.test/image.png"],
        ["https:///missing-host.png"],
        ["file:///tmp/image.png"],
        ["/absolute/path.png"],
        ["one.png", "two.png", "three.png", "four.png", "five.png", "six.png"],
    ],
)
async def test_generate_image_rejects_invalid_reference_names(monkeypatch, references):
    monkeypatch.setattr(
        mcp_server,
        "ensure_env_loaded",
        lambda: pytest.fail("Invalid references should fail before I/O"),
    )
    with pytest.raises(ValueError) as exc:
        await mcp_server.generate_image("A jacket", reference_images=references)
    assert "sig=private" not in str(exc.value)


@pytest.mark.asyncio
async def test_generate_image_reports_mai_errors(monkeypatch):
    set_up_mai(
        monkeypatch,
        lambda _request: httpx.Response(
            400, text="Content policy rejected the prompt."
        ),
    )
    with pytest.raises(RuntimeError, match=r"\(400\): Content policy rejected"):
        await mcp_server.generate_image("A jacket")


@pytest.mark.asyncio
async def test_generate_image_requires_mai_configuration(monkeypatch):
    monkeypatch.setenv("RUNNING_IN_PRODUCTION", "1")
    monkeypatch.delenv("AZURE_MAI_ENDPOINT", raising=False)
    monkeypatch.delenv("AZURE_MAI_IMAGE_DEPLOYMENT", raising=False)
    with pytest.raises(RuntimeError, match="AZURE_MAI_ENDPOINT"):
        await mcp_server.generate_image("A jacket")


def test_prepare_reference_image_applies_exif_rotation():
    img = Image.new("RGB", (40, 20))
    exif = Image.Exif()
    exif[0x0112] = 6  # Orientation: rotate 90 degrees clockwise
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif)

    result = Image.open(
        io.BytesIO(mcp_server.prepare_reference_image(buf.getvalue(), "phone.jpg"))
    )

    assert result.size == (20, 40)
