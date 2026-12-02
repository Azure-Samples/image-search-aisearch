import os
from pathlib import Path

SAMPLE_CONTAINER = "image-embedding-sample-data"


def private_image_container() -> str | None:
    """Return the private dataset's container, or None when using the sample data."""
    return os.getenv("AZURE_IMAGE_CONTAINER") or None


def image_container() -> str:
    return private_image_container() or SAMPLE_CONTAINER


def private_image_directory() -> Path:
    value = os.getenv("IMAGE_SOURCE_DIRECTORY")
    if not value or not Path(value).is_absolute() or not Path(value).is_dir():
        raise ValueError(
            "Set IMAGE_SOURCE_DIRECTORY to an existing absolute directory."
        )
    return Path(value)


def is_image_filename(name: str) -> bool:
    return (
        not name.startswith(".")
        and "/" not in name
        and Path(name).suffix.lower() in {".jpg", ".jpeg", ".png", ".webp", ".gif"}
    )


def is_dataset_image(path: Path) -> bool:
    return is_image_filename(path.name) and not path.is_symlink() and path.is_file()
