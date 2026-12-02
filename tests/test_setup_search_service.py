from unittest.mock import Mock

import image_dataset
import setup_search_service


def test_upload_sample_data_uploads_only_top_level_images(monkeypatch, tmp_path):
    monkeypatch.setenv(
        "AZURE_STORAGE_ACCOUNT_BLOB_URL", "https://example.blob.core.windows.net"
    )
    (tmp_path / "nested").mkdir()
    (tmp_path / "nested" / "image2.jpg").write_bytes(b"nested")
    (tmp_path / "shirt.jpg").write_bytes(b"shirt")
    (tmp_path / "notes.txt").write_text("notes")
    (tmp_path / "link.jpg").symlink_to(tmp_path / "notes.txt")
    service = Mock()
    monkeypatch.setattr(setup_search_service, "BlobServiceClient", service)
    container = service.return_value.get_container_client.return_value
    container.exists.return_value = False
    container.get_blob_client.return_value.exists.return_value = False

    setup_search_service.upload_sample_data(object(), "demo-images", tmp_path)

    service.return_value.get_container_client.assert_called_once_with("demo-images")
    container.create_container.assert_called_once_with()
    container.get_blob_client.assert_called_once_with("shirt.jpg")


def test_default_dataset_settings(monkeypatch):
    monkeypatch.delenv("AZURE_IMAGE_CONTAINER", raising=False)
    monkeypatch.delenv("IMAGE_SOURCE_DIRECTORY", raising=False)
    assert image_dataset.image_container() == "image-embedding-sample-data"
    assert (image_dataset.image_source_directory() / "Picture1.jpg").is_file()


def test_search_resource_names_keep_default_names_and_avoid_collisions():
    assert image_dataset.search_resource_names("image-embedding-index") == (
        "image-embedding-datasource",
        "image-vision-vectorize-skillset",
        "image-embedding-indexer",
    )
    assert image_dataset.search_resource_names("closet-index") == (
        "closet-index-images-datasource",
        "closet-index-images-skillset",
        "closet-index-images-indexer",
    )
