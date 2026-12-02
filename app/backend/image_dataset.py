import os
from pathlib import Path

DEFAULT_CONTAINER = "image-embedding-sample-data"
DEFAULT_SOURCE_DIRECTORY = Path(__file__).resolve().parents[2] / "pictures"


def image_container() -> str:
    return os.getenv("AZURE_IMAGE_CONTAINER") or DEFAULT_CONTAINER


def image_source_directory() -> Path:
    value = os.getenv("IMAGE_SOURCE_DIRECTORY")
    return Path(value) if value else DEFAULT_SOURCE_DIRECTORY


def search_resource_names(index_name: str) -> tuple[str, str, str]:
    return f"{index_name}-datasource", f"{index_name}-skillset", f"{index_name}-indexer"


def is_image_filename(name: str) -> bool:
    return (
        not name.startswith(".")
        and "/" not in name
        and Path(name).suffix.lower() in {".jpg", ".jpeg", ".png", ".webp", ".gif"}
    )


def is_dataset_image(path: Path) -> bool:
    return is_image_filename(path.name) and not path.is_symlink() and path.is_file()
