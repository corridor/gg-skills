import uuid

import pytest

from ggskills.battles.files import LocalFileStore, file_key


def test_file_key_format_and_dotdot_rejected():
    battle_id = uuid.uuid4()
    assert file_key(battle_id, "a", "src/index.html") == f"{battle_id}/a/src/index.html"
    for bad in ["../x", "src/../../x", "..", "/etc/passwd", ""]:
        with pytest.raises(ValueError):
            file_key(battle_id, "a", bad)


async def test_local_file_store_round_trip(tmp_path):
    store = LocalFileStore(tmp_path)
    key = file_key(uuid.uuid4(), "b", "src/index.html")
    await store.put(key, b"<h1>hi</h1>")
    assert await store.get(key) == b"<h1>hi</h1>"
    assert (tmp_path / key).read_bytes() == b"<h1>hi</h1>"
    with pytest.raises(FileNotFoundError):
        await store.get(file_key(uuid.uuid4(), "a", "missing.txt"))


async def test_local_file_store_rejects_escaping_keys(tmp_path):
    store = LocalFileStore(tmp_path / "files")
    for bad in ["x/../../escape", "../escape", "/etc/passwd", ""]:
        with pytest.raises(ValueError):
            await store.put(bad, b"nope")
        with pytest.raises(ValueError):
            await store.get(bad)
    assert not (tmp_path / "escape").exists()
