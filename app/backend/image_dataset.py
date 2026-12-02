import os
from pathlib import Path

SAMPLE_CONTAINER = "image-embedding-sample-data"


def private_image_container() -> str | None:
    container = os.getenv("AZURE_IMAGE_CONTAINER")
    if container:
        if (
            container == SAMPLE_CONTAINER
            or os.environ["AZURE_SEARCH_INDEX"] == "image-embedding-index"
        ):
            raise ValueError(
                "A private dataset needs its own container and search index."
            )
    elif os.getenv("IMAGE_SOURCE_DIRECTORY"):
        raise ValueError(
            "Set AZURE_IMAGE_CONTAINER before using IMAGE_SOURCE_DIRECTORY."
        )
    return container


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
