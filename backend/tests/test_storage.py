from uuid import uuid4

from app.services.storage import LocalStorage


def test_storage_key_is_bounded_for_long_filenames(tmp_path) -> None:
    storage = LocalStorage(tmp_path)
    key, size, _ = storage.save(uuid4(), uuid4(), "f" * 300 + ".png", b"data")

    assert len(key) < 200
    assert size == 4
    assert storage.read(key) == b"data"
