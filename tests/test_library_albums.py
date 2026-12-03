"""Archive and Trash can file the photo into a named Immich album.

Immich hides trashed photos everywhere but its Trash, so a frame's Trash can
instead archive the photo into a "to delete" album that the owner reviews.
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from custom_components.album_slideshow import coordinator as coordinator_module
from custom_components.album_slideshow import immich, text
from custom_components.album_slideshow.const import (
    CONF_IMMICH_API_KEY,
    CONF_IMMICH_URL,
    PROVIDER_IMMICH,
)
from custom_components.album_slideshow.store import SlideshowStore
from tests.test_library_actions import _immich_camera


class _Resp:
    def __init__(self, body=None):
        self.body = body

    def raise_for_status(self):
        return None

    async def json(self):
        return self.body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class _Session:
    def __init__(self, albums):
        self.albums = albums
        self.calls = []

    def get(self, url, *, headers):
        self.calls.append(("GET", url, None))
        return _Resp(self.albums)

    def post(self, url, *, headers, json):
        self.calls.append(("POST", url, json))
        return _Resp({"id": "new-album", "albumName": json["albumName"]})

    def request(self, method, url, *, headers, json):
        self.calls.append((method, url, json))
        return _Resp()


def _client(monkeypatch, albums):
    session = _Session(albums)
    monkeypatch.setattr(immich, "async_get_clientsession", lambda hass: session)
    return immich.ImmichClient(object(), "http://immich.test", "secret"), session


def test_adds_to_the_album_with_that_name(monkeypatch):
    client, session = _client(monkeypatch, [
        {"id": "other", "albumName": "Holidays"},
        {"id": "del", "albumName": "Frames – to delete"},
    ])
    asyncio.run(client.async_add_to_album("Frames – to delete", ["a", "b"]))
    assert session.calls == [
        ("GET", "http://immich.test/api/albums", None),
        ("PUT", "http://immich.test/api/albums/del/assets", {"ids": ["a", "b"]}),
    ]


def test_creates_the_album_when_missing(monkeypatch):
    client, session = _client(monkeypatch, [{"id": "other", "albumName": "Holidays"}])
    asyncio.run(client.async_add_to_album("Frames – archived", ["a"]))
    assert session.calls == [
        ("GET", "http://immich.test/api/albums", None),
        ("POST", "http://immich.test/api/albums", {"albumName": "Frames – archived"}),
        ("PUT", "http://immich.test/api/albums/new-album/assets", {"ids": ["a"]}),
    ]


class _FakeClient:
    calls: list = []

    def __init__(self, _hass, url, key):
        pass

    async def async_archive_assets(self, ids):
        _FakeClient.calls.append(("archive", ids))

    async def async_trash_assets(self, ids):
        _FakeClient.calls.append(("trash", ids))

    async def async_add_to_album(self, name, ids):
        _FakeClient.calls.append(("album", name, ids))


def _coordinator(monkeypatch):
    _FakeClient.calls = []
    monkeypatch.setattr(immich, "ImmichClient", _FakeClient)
    coord = coordinator_module.AlbumCoordinator.__new__(coordinator_module.AlbumCoordinator)
    coord.hass = object()
    coord.provider = PROVIDER_IMMICH
    coord.entry = SimpleNamespace(data={CONF_IMMICH_URL: "http://immich.test", CONF_IMMICH_API_KEY: "k"})
    return coord


def test_trash_with_an_album_archives_into_it_and_never_trashes(monkeypatch):
    coord = _coordinator(monkeypatch)
    asyncio.run(coord.async_change_in_library("trash", ["a"], album="Frames – to delete"))
    assert _FakeClient.calls == [("album", "Frames – to delete", ["a"]), ("archive", ["a"])]


def test_archive_with_an_album_files_it_there(monkeypatch):
    coord = _coordinator(monkeypatch)
    asyncio.run(coord.async_change_in_library("archive", ["a"], album="Frames – archived"))
    assert _FakeClient.calls == [("album", "Frames – archived", ["a"]), ("archive", ["a"])]


def test_trash_without_an_album_still_trashes(monkeypatch):
    coord = _coordinator(monkeypatch)
    asyncio.run(coord.async_change_in_library("trash", ["a"]))
    assert _FakeClient.calls == [("trash", ["a"])]


@pytest.mark.parametrize("action, field", [("archive", "archive_album"), ("trash", "trash_album")])
def test_camera_passes_the_album_set_for_that_action(monkeypatch, action, field):
    async def run():
        cam, _ = await _immich_camera(monkeypatch)
        setattr(cam.store, field, "My album")
        await cam.async_change_in_library(action)
        cam.coordinator.async_change_in_library.assert_awaited_once_with(
            action, ["asset-0"], album="My album"
        )

    asyncio.run(run())


def test_camera_says_when_trash_keeps_the_photo(monkeypatch):
    async def run():
        cam, _ = await _immich_camera(monkeypatch)
        assert cam.extra_state_attributes["trash_to_album"] is False
        cam.store.trash_album = "Frames – to delete"
        assert cam.extra_state_attributes["trash_to_album"] is True

    asyncio.run(run())


@pytest.mark.parametrize("cls, field", [("ArchiveAlbumText", "archive_album"), ("TrashAlbumText", "trash_album")])
def test_album_names_are_set_from_text_entities(cls, field):
    store = SlideshowStore()
    entity = getattr(text, cls)(SimpleNamespace(entry_id="e", title="T"), store)
    asyncio.run(entity.async_set_value("  Frames – to delete "))
    assert getattr(store, field) == "Frames – to delete"
    assert entity.native_value == "Frames – to delete"
    asyncio.run(entity.async_set_value(""))
    assert getattr(store, field) == ""


class _PerAssetSession(_Session):
    """PUT answers 200 with Immich's per-asset results."""

    def __init__(self, albums, results):
        super().__init__(albums)
        self.results = results

    def request(self, method, url, *, headers, json):
        self.calls.append((method, url, json))
        return _Resp(self.results)


def _per_asset_client(monkeypatch, results):
    session = _PerAssetSession([{"id": "del", "albumName": "X"}], results)
    monkeypatch.setattr(immich, "async_get_clientsession", lambda hass: session)
    return immich.ImmichClient(object(), "http://immich.test", "secret")


def test_a_refused_album_add_raises(monkeypatch):
    client = _per_asset_client(monkeypatch, [{"id": "a", "success": False, "error": "no_permission"}])
    with pytest.raises(ValueError, match="no_permission"):
        asyncio.run(client.async_add_to_album("X", ["a"]))


def test_a_photo_already_in_the_album_is_fine(monkeypatch):
    client = _per_asset_client(monkeypatch, [{"id": "a", "success": False, "error": "duplicate"}])
    asyncio.run(client.async_add_to_album("X", ["a"]))


def test_a_failed_album_add_leaves_the_photo_unarchived(monkeypatch):
    coord = _coordinator(monkeypatch)

    async def refuse(self, name, ids):
        raise ValueError("Immich would not add the photo to the album X (no_permission)")

    monkeypatch.setattr(_FakeClient, "async_add_to_album", refuse)
    with pytest.raises(ValueError):
        asyncio.run(coord.async_change_in_library("trash", ["a"], album="X"))
    assert _FakeClient.calls == []


class _SlowResp(_Resp):
    async def json(self):
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        return self.body


def test_frames_acting_together_create_the_album_once(monkeypatch):
    session = _Session([])

    def get(url, *, headers):
        session.calls.append(("GET", url, None))
        return _SlowResp(list(session.albums))

    session.get = get
    created = []

    def post(url, *, headers, json):
        session.calls.append(("POST", url, json))
        session.albums = [{"id": "made", "albumName": json["albumName"]}]
        created.append(json["albumName"])
        return _Resp({"id": "made", "albumName": json["albumName"]})

    session.post = post
    monkeypatch.setattr(immich, "async_get_clientsession", lambda hass: session)

    async def run():
        first = immich.ImmichClient(object(), "http://immich.test", "k1")
        second = immich.ImmichClient(object(), "http://immich.test", "k2")
        await asyncio.gather(first.async_add_to_album("Y", ["a"]), second.async_add_to_album("Y", ["b"]))

    asyncio.run(run())
    assert created == ["Y"]
