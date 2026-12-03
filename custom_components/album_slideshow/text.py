from __future__ import annotations

from homeassistant.components.text import TextEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .const import DOMAIN, DEFAULT_PAIR_DIVIDER_COLOR, PROVIDER_IMMICH, CONF_PROVIDER
from .store import SlideshowStore


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    store: SlideshowStore = hass.data[DOMAIN][entry.entry_id]["store"]
    entities: list[TextEntity] = [PairDividerColorText(entry, store)]
    if entry.data.get(CONF_PROVIDER) == PROVIDER_IMMICH:
        entities += [ArchiveAlbumText(entry, store), TrashAlbumText(entry, store)]
    async_add_entities(entities)


class _StoreText(TextEntity, RestoreEntity):
    """A text setting kept on the slideshow store and restored at startup."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _field = ""
    _key = ""
    _label = ""

    def __init__(self, entry: ConfigEntry, store: SlideshowStore) -> None:
        self.entry = entry
        self.store = store
        self._attr_unique_id = f"{entry.entry_id}_{self._key}"
        self._attr_name = self._label

    def _clean(self, value: str | None) -> str:
        return (value or "").strip()

    @property
    def native_value(self) -> str:
        return getattr(self.store, self._field)

    @property
    def device_info(self):
        return {
            "identifiers": {(DOMAIN, self.entry.entry_id)},
            "name": f"Album Slideshow {self.entry.title}",
            "manufacturer": "Album Slideshow",
        }

    async def async_set_value(self, value: str) -> None:
        setattr(self.store, self._field, self._clean(value))
        self.store.notify()

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.store.add_listener(self.async_write_ha_state)
        old = await self.async_get_last_state()
        if old and old.state not in (None, "unknown", "unavailable"):
            setattr(self.store, self._field, self._clean(old.state))
            self.store.notify()


class PairDividerColorText(_StoreText):
    _attr_icon = "mdi:palette"
    _attr_native_min = 1
    _attr_native_max = 32
    _field = "pair_divider_color"
    _key = "pair_divider_color"
    _label = "Pair divider color"

    def _clean(self, value: str | None) -> str:
        return (value or "").strip() or DEFAULT_PAIR_DIVIDER_COLOR


class ArchiveAlbumText(_StoreText):
    """Immich album that Archive also files the photo into ("" = none)."""

    _attr_icon = "mdi:archive-arrow-down"
    _attr_native_min = 0
    _attr_native_max = 100
    _field = "archive_album"
    _key = "archive_album"
    _label = "Archive album"


class TrashAlbumText(_StoreText):
    """Immich album that Trash archives the photo into instead of trashing it."""

    _attr_icon = "mdi:delete-clock"
    _attr_native_min = 0
    _attr_native_max = 100
    _field = "trash_album"
    _key = "trash_album"
    _label = "Trash album"
