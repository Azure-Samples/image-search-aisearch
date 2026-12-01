import pytest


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
        assert item["url"].startswith("https://")


@pytest.mark.asyncio
async def test_local_dataset_gallery(client, tmp_path):
    (tmp_path / "image1.jpg").write_bytes(b"local photo")
    (tmp_path / "notes.txt").write_text("not an image")
    assert (await client.get("/local-images/image1.jpg")).status_code == 404
    client.app.config["LOCAL_IMAGE_DIRECTORY"] = tmp_path

    results = await (await client.post("/search", json={"search": "shirt"})).get_json()
    assert results[0]["url"] == "/local-images/image1.jpg"
    response = await client.get(results[0]["url"])
    assert response.content_type == "image/jpeg"
    assert await response.get_data() == b"local photo"
    assert (await client.get("/local-images/notes.txt")).status_code == 404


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
