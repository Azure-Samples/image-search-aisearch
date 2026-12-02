from pathlib import Path
from unittest.mock import Mock

import setup_search_service
from image_dataset import SAMPLE_CONTAINER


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
        self.created_public_access: str | None = "unset"
        self.uploaded_blobs: list[str] = []

    def exists(self) -> bool:
        return False

    def create_container(self, public_access: str | None = None) -> None:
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
    fake_container_client.created_public_access = "unset"

    setup_search_service.upload_sample_data(
        credential=object(), container_name=SAMPLE_CONTAINER, is_private=False
    )

    assert fake_container_client.created_public_access is None
    assert fake_container_client.uploaded_blobs == ["image1.jpg"]


def test_private_upload(monkeypatch, tmp_path):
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
    setup_search_service.upload_sample_data(object(), "demo-images", is_private=True)
    service.return_value.get_container_client.assert_called_once_with("demo-images")
    container.create_container.assert_called_once_with()
    container.get_blob_client.assert_called_once_with("shirt.jpg")
