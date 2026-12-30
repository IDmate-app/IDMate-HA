"""IDMate: export HA vehicles to IDMate and import IDMate vehicles into HA."""

from __future__ import annotations

from datetime import timedelta
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_time_interval

from .const import (
    CONF_INTERVAL,
    CONF_MODE,
    CONF_TIDIED,
    CONF_URL,
    DEFAULT_INTERVAL,
    DOMAIN,
    MODE_IMPORT,
)
from .exporter import IdmateExporter
from .importer import IdmateImportCoordinator
from .telemetry import IdmateTelemetry

_LOGGER = logging.getLogger(__name__)

IMPORT_PLATFORMS = [
    Platform.SENSOR,
    Platform.DEVICE_TRACKER,
]


def _merged_config(entry: ConfigEntry) -> dict:
    """Options override data (options flow can re-map entities / interval)."""
    return {**entry.data, **entry.options}


@callback
def _tidy_import(hass: HomeAssistant, entry: ConfigEntry, vehicles: dict) -> None:
    """Once: remove the entities up to 1.5.2 created for values that never came."""
    if entry.data.get(CONF_TIDIED) or not vehicles or not all(v.get("state") for v in vehicles.values()):
        return
    registry = er.async_get(hass)
    known = {
        f"{entry.entry_id}_{device}_{key}"
        for device, v in vehicles.items() for key, value in v["state"].items() if value is not None
    }
    for ent in er.async_entries_for_config_entry(registry, entry.entry_id):
        if ent.domain == "sensor" and ent.unique_id not in known and any(
            ent.unique_id.startswith(f"{entry.entry_id}_{device}_") for device in vehicles
        ):
            registry.async_remove(ent.entity_id)
    hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_TIDIED: True})


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up one config entry — export (HTTP or MQTT) or vehicle import."""
    cfg = _merged_config(entry)

    if cfg.get(CONF_MODE) == MODE_IMPORT:
        coordinator = IdmateImportCoordinator(hass, entry, cfg)
        await coordinator.async_config_entry_first_refresh()
        _tidy_import(hass, entry, coordinator.data or {})
        hass.data.setdefault(DOMAIN, {})[entry.entry_id] = ("import", coordinator, None)
        await hass.config_entries.async_forward_entry_setups(entry, IMPORT_PLATFORMS)
        entry.async_on_unload(entry.add_update_listener(_async_reload_entry))
        return True

    over_http = bool(cfg.get(CONF_URL))
    telem = IdmateExporter(hass, cfg) if over_http else IdmateTelemetry(hass, cfg)
    await hass.async_add_executor_job(telem.start)

    interval = timedelta(seconds=int(cfg.get(CONF_INTERVAL, DEFAULT_INTERVAL)))

    async def _on_interval(_now) -> None:
        if over_http:
            telem.tick()
            if not await telem.async_flush():
                entry.async_start_reauth(hass)  # shown once, HA keeps track
            return
        # tick() reads states (cheap) and hands the publish to paho's network
        # thread; run it in the executor to keep AES off the event loop.
        await hass.async_add_executor_job(telem.tick)

    unsub = async_track_time_interval(hass, _on_interval, interval)
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = ("telemetry", telem, unsub)
    entry.async_on_unload(entry.add_update_listener(_async_reload_entry))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Tear down a config entry."""
    domain_data = hass.data.get(DOMAIN, {})
    data = domain_data.get(entry.entry_id)
    if data is None:
        return True
    kind, obj, unsub = data

    if kind == "import":
        unloaded = await hass.config_entries.async_unload_platforms(
            entry, IMPORT_PLATFORMS
        )
        if unloaded:
            domain_data.pop(entry.entry_id, None)
        return unloaded

    domain_data.pop(entry.entry_id, None)
    if unsub is not None:
        unsub()
    await hass.async_add_executor_job(obj.stop)
    return True


async def _async_reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload when options change."""
    await hass.config_entries.async_reload(entry.entry_id)
