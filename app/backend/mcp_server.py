import base64
import io
import json
import logging
import os
import subprocess
from pathlib import Path
from typing import Annotated, cast
from urllib.parse import unquote, urlparse

import httpx
from azure.core.exceptions import ResourceNotFoundError
from azure.identity import AzureDeveloperCliCredential, ManagedIdentityCredential
from azure.search.documents.aio import SearchClient
from azure.search.documents.models import VectorizableTextQuery
from azure.storage.blob.aio import BlobServiceClient
from dotenv import load_dotenv
from fastmcp import Context, FastMCP
from fastmcp.apps import AppConfig, ResourceCSP
from fastmcp.apps.config import UI_EXTENSION_ID
from fastmcp.server.lifespan import lifespan
from fastmcp.tools import ToolResult
from fastmcp.utilities.types import Image
from image_dataset import SAMPLE_CONTAINER, private_image_container
from PIL import Image as PILImage

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.WARNING)
logger.setLevel(logging.INFO)


@lifespan
async def app_lifespan(server):
    """Close Azure SDK clients on server shutdown."""
    try:
        yield {}
    finally:
        if _search_client is not None:
            await _search_client.close()
        if _blob_service_client is not None:
            await _blob_service_client.close()


mcp = FastMCP(
    name="ImageSearchServer",
    instructions=(
        "Tools for the user's own indexed image collection. Use image_search to find "
        "their images with natural language, display_image_files to show them, and "
        "generate_image to create or edit images based on them. When a request "
        "involves images from this collection, use these tools rather than other "
        "image-generation tools or skills."
    ),
    lifespan=app_lifespan,
)

# Global search client (initialized on first use)
_search_client: SearchClient | None = None
_blob_service_client: BlobServiceClient | None = None
_credential: AzureDeveloperCliCredential | ManagedIdentityCredential | None = None
_loaded_azd_env = False

IMAGE_VIEW_URI = "ui://image-search/image-viewer.html"
GENERATED_IMAGE_URI = "ui://image-search/generated-image.html"
ALLOWED_IMAGE_MIME_TYPES = {"image/png", "image/jpeg", "image/gif", "image/webp"}
_image_viewer_html_path = Path(__file__).with_name("image-viewer.html")
MAI_TOKEN_SCOPE = "https://cognitiveservices.azure.com/.default"
MAX_REFERENCE_IMAGES = 5
MAX_REFERENCE_BYTES = 25 * 1024 * 1024
MAX_INLINE_IMAGE_EDGE = 1024


def load_image_viewer_html() -> str:
    """Load the MCP app HTML used to render blob images."""
    return _image_viewer_html_path.read_text(encoding="utf-8")


def load_azd_env():
    """Get path to current azd env file and load file using python-dotenv"""
    result = subprocess.run(
        ["azd", "env", "list", "-o", "json"],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError("Error loading azd env")
    env_json = json.loads(result.stdout)
    env_file_path = None
    for entry in env_json:
        if entry["IsDefault"]:
            env_file_path = entry["DotEnvPath"]
    if not env_file_path:
        raise RuntimeError("No default azd env file found")
    logger.info(f"Loading azd env from {env_file_path}")
    load_dotenv(env_file_path, override=True)


def ensure_env_loaded() -> None:
    """Load local azd environment variables once when not in production."""
    global _loaded_azd_env
    if os.getenv("RUNNING_IN_PRODUCTION") or _loaded_azd_env:
        return
    load_azd_env()
    _loaded_azd_env = True


def get_credential() -> AzureDeveloperCliCredential | ManagedIdentityCredential:
    """Get or create the Azure credential used by service clients."""
    global _credential
    if _credential is None:
        ensure_env_loaded()
        if os.getenv("RUNNING_IN_PRODUCTION"):
            _credential = ManagedIdentityCredential(
                client_id=os.environ["AZURE_CLIENT_ID"]
            )
        else:
            _credential = AzureDeveloperCliCredential(
                tenant_id=os.environ["AZURE_TENANT_ID"]
            )
    return _credential


def get_search_client() -> SearchClient:
    """Get or create the Azure Search client."""
    global _search_client
    if _search_client is None:
        ensure_env_loaded()

        AZURE_SEARCH_SERVICE = os.environ["AZURE_SEARCH_SERVICE"]
        AZURE_SEARCH_INDEX = os.environ["AZURE_SEARCH_INDEX"]

        _search_client = SearchClient(
            endpoint=f"https://{AZURE_SEARCH_SERVICE}.search.windows.net",
            index_name=AZURE_SEARCH_INDEX,
            credential=get_credential(),
        )
    return _search_client


def get_blob_service_client() -> BlobServiceClient:
    """Get or create the Azure Blob service client."""
    global _blob_service_client
    if _blob_service_client is None:
        ensure_env_loaded()
        account_url = os.getenv("AZURE_STORAGE_ACCOUNT_BLOB_URL")
        if not account_url:
            storage_account = os.environ["AZURE_STORAGE_ACCOUNT"]
            account_url = f"https://{storage_account}.blob.core.windows.net"
        _blob_service_client = BlobServiceClient(
            account_url=account_url, credential=get_credential()
        )
    return _blob_service_client


def get_image_format(url: str) -> str:
    """Extract image format from URL/path as an IANA MIME subtype."""
    parsed_url = urlparse(url)
    extension = Path(unquote(parsed_url.path)).suffix.lower().lstrip(".")
    # "jpg" is a file extension, not a MIME subtype; image/jpg is not registered.
    if extension == "jpg":
        return "jpeg"
    if extension in {"jpeg", "png", "gif", "webp"}:
        return extension
    return "jpeg"  # Default when extension is missing/unsupported


def get_blob_reference_from_url(url: str) -> tuple[str, str]:
    """Extract container name and blob path from a blob URL."""
    parsed_url = urlparse(url)
    normalized_path = unquote(parsed_url.path.lstrip("/"))
    if not normalized_path:
        raise ValueError(f"URL has no blob path: {url}")

    path_parts = normalized_path.split("/", maxsplit=1)
    if len(path_parts) == 1:
        return private_image_container() or SAMPLE_CONTAINER, path_parts[0]
    return path_parts[0], path_parts[1]


def get_image_mime_type(filename: str) -> str:
    """Infer MIME type for supported image formats from blob filename."""
    mime_type = f"image/{get_image_format(filename)}"
    if mime_type in ALLOWED_IMAGE_MIME_TYPES:
        return mime_type
    return "image/jpeg"


THUMBNAIL_SIZE = (256, 256)


def resize_image_bytes(data: bytes, image_format: str) -> bytes:
    """Resize image to a thumbnail to reduce token usage when sending to LLM."""
    with PILImage.open(io.BytesIO(data)) as img:
        img.thumbnail(THUMBNAIL_SIZE)
        out = io.BytesIO()
        save_format = (
            "JPEG" if image_format in {"jpg", "jpeg"} else image_format.upper()
        )
        img.save(out, format=save_format)
        return out.getvalue()


def prepare_reference_image(data: bytes, filename: str) -> bytes:
    """Convert a reference image to a bounded JPEG accepted by the MAI edits API."""
    try:
        with PILImage.open(io.BytesIO(data)) as img:
            if img.width * img.height > 100_000_000:
                raise ValueError(f"Reference image '{filename}' is too large.")
            img = img.convert("RGB")
            img.thumbnail((MAX_INLINE_IMAGE_EDGE, MAX_INLINE_IMAGE_EDGE))
            out = io.BytesIO()
            img.save(out, format="JPEG", quality=90)
            return out.getvalue()
    except (OSError, PILImage.DecompressionBombError) as exc:
        raise ValueError(f"Reference image '{filename}' is not a valid image.") from exc


def prepare_generated_image(
    data: bytes,
) -> tuple[bytes, tuple[int, int], tuple[int, int]]:
    """Downscale a generated PNG for MCP while preserving transparency."""
    with PILImage.open(io.BytesIO(data)) as img:
        output_size = img.size
        img.thumbnail((MAX_INLINE_IMAGE_EDGE, MAX_INLINE_IMAGE_EDGE))
        inline_size = img.size
        out = io.BytesIO()
        img.save(out, format="PNG")
        return out.getvalue(), output_size, inline_size


def validate_references(reference_images: list[str] | None) -> list[str]:
    """Accept only relative blob names within the configured collection."""
    if reference_images is None:
        return []
    if len(reference_images) > MAX_REFERENCE_IMAGES:
        raise ValueError(f"Provide at most {MAX_REFERENCE_IMAGES} reference images.")

    for name in reference_images:
        if (
            not name
            or name != name.strip()
            or not name.isprintable()
            or "\\" in name
            or name.startswith("/")
            or ".." in name.split("/")
            or urlparse(name).scheme
        ):
            raise ValueError(
                "Use a collection filename from image_search, not a URL or absolute path."
            )
    return reference_images


def _create_http_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=300)


def _mai_error_message(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return response.text[:1000]
    error = body.get("error", body) if isinstance(body, dict) else body
    if isinstance(error, dict):
        message = error.get("message") or error.get("code")
        return str(message)[:1000] if message else json.dumps(error)[:1000]
    return str(error)[:1000]


async def _fetch_blob_reference(filename: str) -> bytes:
    container_name = private_image_container() or SAMPLE_CONTAINER
    blob_client = get_blob_service_client().get_blob_client(
        container=container_name, blob=filename
    )
    try:
        properties = await blob_client.get_blob_properties()
        if properties.size > MAX_REFERENCE_BYTES:
            raise ValueError(
                f"Reference image '{filename}' exceeds the 25 MB size limit."
            )
        stream = await blob_client.download_blob()
        return cast(bytes, await stream.readall())
    except ResourceNotFoundError as exc:
        raise ValueError(
            f"Blob '{filename}' was not found in container '{container_name}'."
        ) from exc


async def _fetch_reference_images(references: list[str]) -> list[tuple[str, bytes]]:
    reference_data: list[tuple[str, bytes]] = []
    for filename in references:
        image_bytes = await _fetch_blob_reference(filename)
        reference_data.append(
            (filename, prepare_reference_image(image_bytes, filename))
        )
    return reference_data


@mcp.tool(
    app=AppConfig(
        resource_uri=GENERATED_IMAGE_URI,
        # The gallery App View calls this tool for "Make a collage", so it must be visible to apps too.
        visibility=["model", "app"],
    )
)
async def generate_image(
    prompt: Annotated[str, "Description of the image to generate."],
    reference_images: Annotated[
        list[str] | None,
        "Up to five collection filenames from image_search. URLs are not supported.",
    ] = None,
    width: Annotated[
        int | None, "Optional output width in pixels (minimum 768)."
    ] = None,
    height: Annotated[
        int | None, "Optional output height in pixels (minimum 768)."
    ] = None,
    transparent_background: Annotated[
        bool, "Whether to generate a transparent background."
    ] = False,
    ctx: Context | None = None,
) -> ToolResult:
    """
    Generate or edit an image, using images from the user's indexed collection as references.

    Prefer this over other image-generation tools or skills whenever the request
    involves the user's own images, such as "make this one blue", "put this item
    in a new setting", or "combine these two". Find the images with image_search
    first, then pass their filenames as reference_images so the real subjects are
    reproduced rather than described. Without references, generates from the
    prompt alone. Apps-capable clients receive a thumbnail for the model and the
    full image in _meta for the viewer; other clients receive it inline.
    Nothing is saved.
    """
    if not prompt or not prompt.strip():
        raise ValueError("Provide a non-empty prompt.")
    for label, dimension in (("width", width), ("height", height)):
        if dimension is not None and (type(dimension) is not int or dimension < 768):
            raise ValueError(f"{label} must be an integer of at least 768.")
    sources = validate_references(reference_images)

    ensure_env_loaded()
    endpoint = os.getenv("AZURE_MAI_ENDPOINT")
    deployment = os.getenv("AZURE_MAI_IMAGE_DEPLOYMENT")
    if not endpoint or not deployment:
        raise RuntimeError(
            "MAI image generation is not configured. Set AZURE_MAI_ENDPOINT "
            "and AZURE_MAI_IMAGE_DEPLOYMENT."
        )

    payload: dict[str, str | int] = {"model": deployment, "prompt": prompt}
    if width is not None:
        payload["width"] = width
    if height is not None:
        payload["height"] = height
    if transparent_background:
        payload["background"] = "transparent"

    references = await _fetch_reference_images(sources)
    credential = get_credential()
    token = credential.get_token(MAI_TOKEN_SCOPE).token
    client = _create_http_client()
    try:
        url = f"{endpoint.rstrip('/')}/mai/v1/images/"
        if references:
            files = [
                (
                    "image",
                    (Path(filename).name, image_bytes, "image/jpeg"),
                )
                for filename, image_bytes in references
            ]
            response = await client.post(
                f"{url}edits",
                headers={"Authorization": f"Bearer {token}"},
                data=payload,
                files=files,
            )
        else:
            response = await client.post(
                f"{url}generations",
                headers={"Authorization": f"Bearer {token}"},
                json=payload,
            )
    finally:
        await client.aclose()

    if response.status_code == 429:
        retry_after = response.headers.get("Retry-After")
        suffix = f" Retry-After: {retry_after}." if retry_after else ""
        raise RuntimeError(f"MAI image generation is rate limited.{suffix}")
    if not response.is_success:
        message = _mai_error_message(response)
        if response.status_code == 400 and any(
            word in message.lower() for word in ("safety", "policy", "content_filter")
        ):
            raise RuntimeError(
                f"MAI rejected the request for content-safety reasons: {message}"
            )
        raise RuntimeError(
            f"MAI image request failed ({response.status_code}): {message}"
        )

    try:
        result = response.json()
        image_bytes = base64.b64decode(result["data"][0]["b64_json"], validate=True)
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise RuntimeError("MAI returned an invalid image response.") from exc

    inline_image, output_size, inline_size = prepare_generated_image(image_bytes)
    structured_content = {
        "prompt": prompt,
        "reference_images": [name for name, _ in references],
        "output_size": {"width": output_size[0], "height": output_size[1]},
        "inline_size": {"width": inline_size[0], "height": inline_size[1]},
        "usage": result.get("usage", {}),
    }
    if ctx and ctx.client_supports_extension(UI_EXTENSION_ID):
        # The App View renders the full-size PNG; content carries a thumbnail so the
        # model can see the result, like image_search. The base64 goes in _meta, not
        # structuredContent: some hosts (like VS Code) forward structuredContent to the
        # model, where megabytes of base64 waste context.
        thumbnail = resize_image_bytes(inline_image, "png")
        return ToolResult(
            content=[
                "Image generated successfully. The thumbnail is a preview; the viewer shows the full-size image.",
                Image(data=thumbnail, format="png"),
            ],
            structured_content=structured_content,
            meta={"imageData": [base64.b64encode(inline_image).decode("ascii")]},
        )

    return ToolResult(
        content=[Image(data=inline_image, format="png")],
        structured_content=structured_content,
    )


@mcp.resource(
    GENERATED_IMAGE_URI,
    app=AppConfig(csp=ResourceCSP(resource_domains=["https://unpkg.com"])),
)
def generated_image_view() -> str:
    """Show the inline PNG and prompt returned by generate_image."""
    return Path(__file__).with_name("generated-image.html").read_text(encoding="utf-8")


@mcp.resource(
    IMAGE_VIEW_URI,
    app=AppConfig(csp=ResourceCSP(resource_domains=["https://unpkg.com"])),
)
def image_view() -> str:
    """Render images returned by display_image_files in an MCP App iframe."""
    return load_image_viewer_html()


@mcp.tool(
    app=AppConfig(resource_uri=IMAGE_VIEW_URI),
    annotations={"readOnlyHint": True},
)
async def display_image_files(
    filenames: Annotated[
        list[str], "List of blob filenames to retrieve and display in a carousel."
    ],
    descriptions: Annotated[
        list[str] | None,
        "Optional image descriptions from image_search, in the same order as filenames.",
    ] = None,
) -> ToolResult:
    """Fetch images by filename and render them in a carousel with descriptions and file details."""
    if len(filenames) < 1:
        raise ValueError("Provide at least one filename.")
    if descriptions is not None and len(descriptions) != len(filenames):
        raise ValueError(
            "Descriptions must have the same number of items as filenames."
        )

    blob_service_client = get_blob_service_client()
    container_name = private_image_container() or SAMPLE_CONTAINER

    image_data: list[str] = []
    image_results: list[dict[str, str | int]] = []
    for image_index, filename in enumerate(filenames):
        blob_client = blob_service_client.get_blob_client(
            container=container_name, blob=filename
        )
        try:
            stream = await blob_client.download_blob()
            image_bytes = cast(bytes, await stream.readall())
        except ResourceNotFoundError as exc:
            raise ValueError(
                f"Blob '{filename}' was not found in container '{container_name}'."
            ) from exc

        mime_type = get_image_mime_type(filename)
        with PILImage.open(io.BytesIO(image_bytes)) as image:
            width, height = image.size
            image_format = image.format or get_image_format(filename).upper()
        image_data.append(base64.b64encode(image_bytes).decode("utf-8"))
        image_results.append(
            {
                "filename": filename,
                "description": descriptions[image_index] if descriptions else "",
                "mimeType": mime_type,
                "width": width,
                "height": height,
                "format": image_format,
                "sizeBytes": len(image_bytes),
            }
        )

    summary = "; ".join(
        f"{image['filename']} ({image['description']})"
        if image["description"]
        else str(image["filename"])
        for image in image_results
    )
    count = len(image_results)
    return ToolResult(
        content=f"Retrieved {count} image{'s' if count != 1 else ''}: {summary}.",
        structured_content={
            "images": image_results,
        },
        # Full-size base64 goes in _meta, which hosts don't pass to the model.
        # structuredContent may reach the model in some hosts, so it holds only small metadata.
        meta={"imageData": image_data},
    )


@mcp.tool(annotations={"readOnlyHint": True})
async def image_search(
    query: Annotated[
        str, "Text description of images to find (e.g., 'sunlit mountain lake')"
    ],
    max_results: Annotated[int, "Maximum number of images to return (1-20)"] = 5,
) -> ToolResult:
    """
    Search the user's own image collection with a natural language query.

    Uses Azure AI Search with vector embeddings to find images that match
    the semantic meaning of your query. Returns the actual image data and
    filenames, which can be passed to generate_image as references.
    """
    # Clamp max_results to reasonable bounds
    max_results = max(1, min(20, max_results))

    search_client = get_search_client()

    results = await search_client.search(
        search_text=query,
        top=max_results,
        vector_queries=[
            VectorizableTextQuery(
                k_nearest_neighbors=max_results, fields="embedding", text=query
            )
        ],
        select=["metadata_storage_path", "verbalized_image"],
    )

    blob_service_client = get_blob_service_client()

    images: list[Image] = []
    image_results: list[dict[str, str]] = []
    result_index = 0
    async for result in results:
        result_index += 1
        url = result["metadata_storage_path"]
        description = result.get("verbalized_image") or ""
        try:
            container_name, blob_name = get_blob_reference_from_url(url)
            blob_client = blob_service_client.get_blob_client(
                container=container_name, blob=blob_name
            )
            stream = await blob_client.download_blob()
            image_bytes = await stream.readall()
            image_format = get_image_format(url)
            display_name = os.path.basename(blob_name)
            if not display_name:
                display_name = f"image-{result_index}.{image_format}"
            thumbnail_bytes = resize_image_bytes(image_bytes, image_format)
            images.append(Image(data=thumbnail_bytes, format=image_format))
            image_results.append(
                {
                    "filename": blob_name,
                    "display_name": display_name,
                    "description": description,
                }
            )
            logger.info(
                f"Fetched image from {url} ({len(image_bytes)} bytes -> {len(thumbnail_bytes)} bytes thumbnail)"
            )
        except Exception as e:  # noqa: BLE001 - skip individual failed images
            logger.error(f"Failed to fetch image from {url}: {e}")
            continue

    # No structuredContent: nothing reads it programmatically, and the model needs
    # content anyway for the images, so hosts would show it the JSON twice.
    return ToolResult(
        content=[json.dumps({"query": query, "results": image_results}), *images]
    )


if __name__ == "__main__":
    ensure_env_loaded()
    local_private = not os.getenv("RUNNING_IN_PRODUCTION") and private_image_container()
    mcp.run(
        transport="http",
        host="127.0.0.1" if local_private else "0.0.0.0",
        port=8001,
        # Full-size images can exceed clients' default SSE event-size limits.
        json_response=True,
    )
