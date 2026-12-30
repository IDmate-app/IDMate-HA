"""Shared base entity for imported IDMate vehicles."""

from __future__ import annotations

from collections.abc import Callable, Iterable

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .importer import IdmateImportCoordinator


@callback
def add_when_known(
    hass: HomeAssistant,
    entry: ConfigEntry,
    coordinator: IdmateImportCoordinator,
    async_add_entities: AddEntitiesCallback,
    platform: str,
    parts: Iterable[tuple[str, tuple[str, ...], Callable]],
) -> None:
    """Create an entity once IDMate knows its value, now or at a later poll.

    parts: (unique id suffix, state fields it needs, make(device, vehicle)).
    An entity that existed before is always set up again: a value that is
    missing for the moment makes it unavailable, it does not vanish."""
    registry = er.async_get(hass)
    added: set[tuple[str, str]] = set()

    @callback
    def _check() -> None:
        new = []
        for device, vehicle in (coordinator.data or {}).items():
            state = vehicle.get("state") or {}
            for suffix, fields, make in parts:
                if (device, suffix) in added:
                    continue
                unique_id = f"{entry.entry_id}_{device}_{suffix}"
                if all(state.get(f) is not None for f in fields) or registry.async_get_entity_id(
                    platform, DOMAIN, unique_id
                ):
                    added.add((device, suffix))
                    new.append(make(device, vehicle))
        if new:
            async_add_entities(new)

    _check()
    entry.async_on_unload(coordinator.async_add_listener(_check))


class IdmateVehicleEntity(CoordinatorEntity[IdmateImportCoordinator]):
    """Base for all entities of one imported vehicle."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: IdmateImportCoordinator,
        entry_id: str,
        device: str,
        vehicle: dict,
    ) -> None:
        super().__init__(coordinator)
        self._device = device
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{entry_id}_{device}")},
            name=vehicle.get("name") or device,
            model=vehicle.get("model") or None,
            manufacturer="IDMate",
            serial_number=device,
        )

    @property
    def _vehicle(self) -> dict:
        return (self.coordinator.data or {}).get(self._device) or {}

    @property
    def _state(self) -> dict:
        return self._vehicle.get("state") or {}

    @property
    def available(self) -> bool:
        return super().available and self._device in (self.coordinator.data or {})
