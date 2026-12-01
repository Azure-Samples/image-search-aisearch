from pathlib import Path
from unittest.mock import Mock

import pytest
import setup_search_service
from image_dataset import SAMPLE_CONTAINER, private_image_container


class FakeBlobClient:
    def __init__(self, blob_name: str, uploaded_blobs: list[str]):
        self.blob_name = blob_name
        self.uploaded_blobs = uploaded_blobs

    def exists(self) -> bool:
        return False

    def upload_blob(self, data) -> None:
        data.read()
        self.uploaded_blobs.append(self.blob_name)


class FakeContainerClient:
    def __init__(self) -> None:
        self.created_public_access: str | None = None
        self.uploaded_blobs: list[str] = []

    def exists(self) -> bool:
        return False

    def create_container(self, public_access: str | None) -> None:
        self.created_public_access = public_access

    def get_blob_client(self, blob_name: str) -> FakeBlobClient:
        return FakeBlobClient(blob_name, self.uploaded_blobs)


class FakeBlobServiceClient:
    def __init__(self, *, account_url: str, credential) -> None:
        self.account_url = account_url
        self.credential = credential

    def get_container_client(self, name: str) -> FakeContainerClient:
        assert name == SAMPLE_CONTAINER
        return fake_container_client


fake_container_client = FakeContainerClient()


def test_upload_sample_data_reads_only_top_level_pictures(
    monkeypatch, tmp_path: Path
) -> None:
    pictures_dir = tmp_path / "pictures"
    nested_dir = pictures_dir / "nested"
    nested_dir.mkdir(parents=True)
    (pictures_dir / "image1.jpg").write_bytes(b"root")
    (nested_dir / "image2.jpg").write_bytes(b"nested")

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv(
        "AZURE_STORAGE_ACCOUNT_BLOB_URL", "https://example.blob.core.windows.net"
    )
    monkeypatch.setattr(
        setup_search_service, "BlobServiceClient", FakeBlobServiceClient
    )

    fake_container_client.uploaded_blobs.clear()
    fake_container_client.created_public_access = None

    setup_search_service.upload_sample_data(credential=object(), private_container=None)

    assert fake_container_client.created_public_access == "blob"
    assert fake_container_client.uploaded_blobs == ["image1.jpg"]


def test_private_upload(monkeypatch, tmp_path):
    monkeypatch.setenv("AZURE_IMAGE_CONTAINER", "demo-images")
    monkeypatch.setenv("AZURE_SEARCH_INDEX", "demo-index")
    monkeypatch.setenv(
        "AZURE_STORAGE_ACCOUNT_BLOB_URL", "https://example.blob.core.windows.net"
    )
    monkeypatch.setenv("IMAGE_SOURCE_DIRECTORY", str(tmp_path))
    (tmp_path / "shirt.jpg").write_bytes(b"shirt")
    (tmp_path / "notes.txt").write_text("private notes")
    (tmp_path / "link.jpg").symlink_to(tmp_path / "notes.txt")
    service = Mock()
    monkeypatch.setattr(setup_search_service, "BlobServiceClient", service)
    container = service.return_value.get_container_client.return_value
    container.exists.return_value = False
    container.get_blob_client.return_value.exists.return_value = False
    setup_search_service.upload_sample_data(object(), private_image_container())
    service.return_value.get_container_client.assert_called_once_with("demo-images")
    container.create_container.assert_called_once_with(public_access=None)
    container.get_blob_client.assert_called_once_with("shirt.jpg")

    container.exists.return_value = True
    container.get_container_properties.return_value.public_access = "blob"
    with pytest.raises(ValueError, match="public container"):
        setup_search_service.upload_sample_data(object(), private_image_container())
    container.get_blob_client.assert_called_once()

    monkeypatch.setenv("AZURE_SEARCH_INDEX", "image-embedding-index")
    with pytest.raises(ValueError, match="own container and search index"):
        private_image_container()
