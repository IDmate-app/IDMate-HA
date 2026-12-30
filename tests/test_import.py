"""Import from IDMate: every vehicle brings its sensors and a location tracker."""

from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.idmate_telemetry.const import DOMAIN

URL = "http://192.0.2.10:3004"
CFG = {"mode": "import", "import_url": URL, "import_token": "tok"}


def _vehicle(**state):
    return {"vehicles": [{"device": "car1", "name": "Car One", "model": "", "state": state}]}


async def _setup(hass, aioclient_mock, **state):
    aioclient_mock.get(f"{URL}/api/ha/vehicles", json=_vehicle(**state))
    entry = MockConfigEntry(domain=DOMAIN, data=CFG)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_tracker_is_there_and_not_hidden(hass, aioclient_mock):
    await _setup(hass, aioclient_mock, lat=10.5, lon=20.25, odometer=1234.7)
    state = hass.states.get("device_tracker.car_one")
    assert state.state == "not_home"
    assert (state.attributes["latitude"], state.attributes["longitude"]) == (10.5, 20.25)
    ent = er.async_get(hass).async_get("device_tracker.car_one")
    assert ent.entity_category is None and ent.disabled_by is None and ent.device_id


async def test_entities_of_an_earlier_version_are_updated(hass, aioclient_mock):
    entry = MockConfigEntry(domain=DOMAIN, data=CFG)
    entry.add_to_hass(hass)
    reg = er.async_get(hass)
    old = reg.async_get_or_create("device_tracker", DOMAIN, f"{entry.entry_id}_car1_location", config_entry=entry,
                                  suggested_object_id="mine", entity_category=er.EntityCategory.DIAGNOSTIC)
    odo = reg.async_get_or_create("sensor", DOMAIN, f"{entry.entry_id}_car1_odometer", config_entry=entry,
                                  suggested_object_id="odo")
    aioclient_mock.get(f"{URL}/api/ha/vehicles", json=_vehicle(lat=10.5, lon=20.25, odometer=1234.7))
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert reg.async_get(old.entity_id).entity_category is None
    assert hass.states.get(old.entity_id).attributes["latitude"] == 10.5
    assert reg.async_get(odo.entity_id).options["sensor"]["suggested_display_precision"] == 0


async def test_tracker_without_position_is_unavailable(hass, aioclient_mock):
    await _setup(hass, aioclient_mock, soc=50)
    assert hass.states.get("device_tracker.car_one").state == "unavailable"
