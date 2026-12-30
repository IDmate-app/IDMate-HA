"""Guess which entity of a Home Assistant device holds which vehicle value."""

from __future__ import annotations

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er

from .const import (
    CONF_CABIN_TEMP,
    CONF_EXT_TEMP,
    CONF_HEADING,
    CONF_LOCATION,
    CONF_ODOMETER,
    CONF_POWER,
    CONF_RANGE,
    CONF_SOC,
    CONF_SOE,
    CONF_SPEED,
)

# field: (units that fit, words in order of preference, words that rule it out)
_RULES = {
    CONF_SOC: (
        {"%"},
        ("battery_level", "state_of_charge", "ladestand", "ladezustand", "soc", "battery", "batterie"),
        ("limit", "usable", "target", "ziel", "health", "12v", "tyre", "tire"),
    ),
    CONF_SPEED: (
        {"km/h", "mph"},
        ("speed", "geschwindigkeit", "tempo"),
        ("wind", "limit", "max", "average", "charge", "charging"),
    ),
    CONF_ODOMETER: ({"km", "mi", "m"}, ("odometer", "kilometerstand", "mileage"), ()),
    CONF_RANGE: (
        {"km", "mi", "m"},
        ("rated_battery_range", "battery_range", "range", "reichweite"),
        ("ideal", "added", "at_arrival"),
    ),
    CONF_POWER: (
        {"kW", "W"},
        ("battery_power", "power", "leistung"),
        ("charger", "charging", "max", "limit", "climate", "hvac", "klima"),
    ),
    CONF_EXT_TEMP: (
        {"°C"},
        ("outside_temp", "outside", "exterior", "aussentemperatur", "außentemperatur", "aussen", "außen"),
        (),
    ),
    CONF_CABIN_TEMP: ({"°C"}, ("inside_temp", "inside", "interior", "cabin", "innentemperatur", "innen"), ("setting",)),
    CONF_SOE: ({"kWh", "Wh"}, ("energy_remaining", "energy_left", "restenergie", "energieinhalt"), ()),
    CONF_HEADING: ({"°"}, ("heading", "fahrtrichtung"), ()),
}


@callback
def suggest_entities(hass: HomeAssistant, device_id: str | None) -> dict[str, str]:
    """{config key: entity id} for the entities of one device."""
    if not device_id:
        return {}
    found: dict[str, str] = {}
    sensors = []
    for ent in er.async_entries_for_device(er.async_get(hass), device_id):
        if ent.domain == "device_tracker":
            found.setdefault(CONF_LOCATION, ent.entity_id)
        elif ent.domain == "sensor":
            state = hass.states.get(ent.entity_id)
            unit = state.attributes.get("unit_of_measurement") if state else None
            text = " ".join(
                str(x) for x in (ent.entity_id, ent.name, ent.original_name, ent.translation_key) if x
            ).lower()
            sensors.append((ent.entity_id, unit or ent.unit_of_measurement, text))
    for key, (units, words, never) in _RULES.items():
        fits = [(eid, text) for eid, unit, text in sensors if unit in units and not any(w in text for w in never)]
        for word in words:
            hit = next((eid for eid, text in fits if word in text or word.replace("_", " ") in text), None)
            if hit:
                found[key] = hit
                break
    return found
