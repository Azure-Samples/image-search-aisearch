import json
import logging
import mimetypes
import os
import subprocess
from pathlib import Path
from urllib.parse import unquote, urlsplit

from azure.core.exceptions import ResourceNotFoundError
from azure.identity import AzureDeveloperCliCredential, ManagedIdentityCredential
from azure.search.documents.aio import SearchClient
from azure.search.documents.models import VectorizableTextQuery
from azure.storage.blob.aio import BlobServiceClient
from dotenv import load_dotenv
from image_dataset import image_container, is_image_filename
from quart import (
    Blueprint,
    Quart,
    Response,
    abort,
    current_app,
    jsonify,
    request,
    send_from_directory,
    url_for,
)

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.DEBUG)

CONFIG_SEARCH_CLIENT = "search_client"
CONFIG_BLOB_SERVICE_CLIENT = "blob_service_client"
CONFIG_IMAGE_CONTAINER = "image_container"

bp = Blueprint("routes", __name__, static_folder="static")
# Fix Windows registry issue with mimetypes
mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("text/css", ".css")


@bp.route("/")
async def index():
    return await bp.send_static_file("index.html")


@bp.route("/favicon.ico")
async def favicon():
    return await bp.send_static_file("favicon.ico")


@bp.route("/assets/<path:path>")
async def assets(path):
    return await send_from_directory(
        Path(__file__).resolve().parent / "static" / "assets", path
    )


@bp.route("/search", methods=["POST"])
async def search():
    if not request.is_json:
        return jsonify({"error": "request must be json"}), 415
    request_json = await request.get_json()
    search_text = request_json.get("search", "*")
    size = request_json.get("size", 10)
    search_client: SearchClient = current_app.config[CONFIG_SEARCH_CLIENT]
    results = await search_client.search(
        search_text=None,
        top=size,
        vector_queries=[
            VectorizableTextQuery(
                k_nearest_neighbors=size, fields="embedding", text=search_text
            )
        ],
        select="metadata_storage_path",
    )
    response_results = []
    async for result in results:
        # The indexed blob URL isn't readable by browsers because the container is private,
        # so link to the /images proxy route using the blob name.
        # Setup uploads only top-level images, so the blob name has no folder path.
        filename = unquote(
            urlsplit(result["metadata_storage_path"]).path.rsplit("/", 1)[-1]
        )
        url = url_for("routes.image", filename=filename)
        response_results.append({"score": result["@search.score"], "url": url})
    return jsonify(response_results)


@bp.get("/images/<filename>")
async def image(filename: str):
    # The app reads images with its own identity, so the container can stay private.
    if not is_image_filename(filename):
        abort(404)
    blob_service_client: BlobServiceClient = current_app.config[
        CONFIG_BLOB_SERVICE_CLIENT
    ]
    blob_client = blob_service_client.get_blob_client(
        container=current_app.config[CONFIG_IMAGE_CONTAINER], blob=filename
    )
    try:
        stream = await blob_client.download_blob()
    except ResourceNotFoundError:
        abort(404)
    content_type = stream.properties.content_settings.content_type
    if not content_type or not content_type.startswith("image/"):
        content_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
    return Response(
        await stream.readall(),
        content_type=content_type,
        headers={"Cache-Control": "private, max-age=3600"},
    )


@bp.before_app_serving
def setup_clients():
    AZURE_SEARCH_SERVICE = os.environ["AZURE_SEARCH_SERVICE"]
    AZURE_SEARCH_INDEX = os.environ["AZURE_SEARCH_INDEX"]
    if os.getenv("RUNNING_IN_PRODUCTION"):
        credential = ManagedIdentityCredential(client_id=os.environ["AZURE_CLIENT_ID"])
    else:
        credential = AzureDeveloperCliCredential(
            tenant_id=os.environ["AZURE_TENANT_ID"]
        )
    search_client = SearchClient(
        endpoint=f"https://{AZURE_SEARCH_SERVICE}.search.windows.net",
        index_name=AZURE_SEARCH_INDEX,
        credential=credential,
    )
    current_app.config[CONFIG_SEARCH_CLIENT] = search_client
    blob_account_url = os.getenv("AZURE_STORAGE_ACCOUNT_BLOB_URL") or (
        f"https://{os.environ['AZURE_STORAGE_ACCOUNT']}.blob.core.windows.net"
    )
    current_app.config[CONFIG_BLOB_SERVICE_CLIENT] = BlobServiceClient(
        account_url=blob_account_url, credential=credential
    )
    current_app.config[CONFIG_IMAGE_CONTAINER] = image_container()


@bp.after_app_serving
async def close_clients():
    await current_app.config[CONFIG_SEARCH_CLIENT].close()
    await current_app.config[CONFIG_BLOB_SERVICE_CLIENT].close()


def load_azd_env():
    """Get path to current azd env file and load file using python-dotenv"""
    result = subprocess.run(
        "azd env list -o json",
        shell=True,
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


def create_app():
    app = Quart(__name__)
    app.register_blueprint(bp)

    # Level should be one of https://docs.python.org/3/library/logging.html#logging-levels
    default_level = "INFO"  # In development, log more verbosely
    if os.getenv("RUNNING_IN_PRODUCTION"):  # In production, don't log as heavily
        default_level = "WARNING"
    logging.basicConfig(level=os.getenv("APP_LOG_LEVEL", default_level))

    if not os.getenv("RUNNING_IN_PRODUCTION"):
        load_azd_env()

    return app
