from unittest import mock

import pytest
from azure.core.exceptions import ResourceNotFoundError

import app


@pytest.mark.asyncio
async def test_index(client):
    """Test that the index route returns successfully"""
    response = await client.get("/")
    assert response.status_code == 200


@pytest.mark.asyncio
async def test_favicon(client):
    """Test that the favicon route returns successfully"""
    response = await client.get("/favicon.ico")
    assert response.status_code == 200
    assert response.content_type.startswith("image")


@pytest.mark.asyncio
async def test_search_request_must_be_json(client):
    """Test that search endpoint requires JSON"""
    response = await client.post("/search")
    assert response.status_code == 415
    result = await response.get_json()
    assert result["error"] == "request must be json"


@pytest.mark.asyncio
async def test_search_basic(client):
    """Test basic search functionality"""
    response = await client.post(
        "/search",
        json={
            "search": "nature images",
            "size": 10,
        },
    )
    assert response.status_code == 200
    result = await response.get_json()
    assert isinstance(result, list)
    assert len(result) > 0
    # Check that results have expected structure
    for item in result:
        assert "score" in item
        assert "url" in item
        assert item["url"].startswith("/images/")


def mock_blob_service(blobs):
    def get_blob_client(container, blob):
        async def download_blob():
            if (container, blob) not in blobs:
                raise ResourceNotFoundError("missing")
            content_type = "image/jpeg" if blob.endswith(".jpg") else None
            return mock.Mock(
                properties=mock.Mock(
                    content_settings=mock.Mock(content_type=content_type)
                ),
                readall=mock.AsyncMock(return_value=blobs[(container, blob)]),
            )

        return mock.Mock(download_blob=download_blob)

    return mock.Mock(get_blob_client=get_blob_client, close=mock.AsyncMock())


@pytest.mark.asyncio
async def test_search_results_served_from_blob_container(client):
    client.app.config["blob_service_client"] = mock_blob_service(
        {("image-embedding-sample-data", "image1.jpg"): b"photo"}
    )

    results = await (await client.post("/search", json={"search": "shirt"})).get_json()
    assert results[0]["url"] == "/images/image1.jpg"
    response = await client.get(results[0]["url"])
    assert response.status_code == 200
    assert response.content_type == "image/jpeg"
    assert await response.get_data() == b"photo"
    assert (await client.get("/images/missing.jpg")).status_code == 404
    assert (await client.get("/images/notes.txt")).status_code == 404


@pytest.mark.asyncio
async def test_private_dataset_images_come_from_private_container(
    mock_env, mock_search_client, monkeypatch
):
    monkeypatch.setenv("AZURE_SEARCH_INDEX", "closet-index")
    monkeypatch.setenv("AZURE_IMAGE_CONTAINER", "closet-images")
    quart_app = app.create_app()
    async with quart_app.test_app() as test_app:
        test_app.app.config["blob_service_client"] = mock_blob_service(
            {("closet-images", "coat.png"): b"coat"}
        )
        response = await test_app.test_client().get("/images/coat.png")
        assert response.status_code == 200
        assert response.content_type == "image/png"
        assert await response.get_data() == b"coat"


@pytest.mark.asyncio
async def test_search_default_size(client):
    """Test search with default size parameter"""
    response = await client.post(
        "/search",
        json={
            "search": "photos",
        },
    )
    assert response.status_code == 200
    result = await response.get_json()
    assert isinstance(result, list)


@pytest.mark.asyncio
async def test_search_empty_query(client):
    """Test search with empty query defaults to match all"""
    response = await client.post(
        "/search",
        json={},
    )
    assert response.status_code == 200
    result = await response.get_json()
    assert isinstance(result, list)
