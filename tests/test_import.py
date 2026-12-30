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


async def _poll(hass, aioclient_mock, entry, **state):
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{URL}/api/ha/vehicles", json=_vehicle(**state))
    await hass.data[DOMAIN][entry.entry_id][1].async_refresh()
    await hass.async_block_till_done()


def _ids(hass, entry):
    return {e.unique_id.split("_car1_")[1]
            for e in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)}


async def test_only_known_values_become_entities_and_more_come_later(hass, aioclient_mock):
    entry = await _setup(hass, aioclient_mock, soc=50, voltage=None)
    assert _ids(hass, entry) == {"soc"}
    await _poll(hass, aioclient_mock, entry, soc=51, voltage=400, lat=10.5, lon=20.25)
    assert _ids(hass, entry) == {"soc", "voltage", "location"}
    assert hass.states.get("sensor.car_one_voltage").state == "400"
    assert hass.states.get("device_tracker.car_one").attributes["latitude"] == 10.5


async def test_missing_value_makes_unavailable_and_survives_a_restart(hass, aioclient_mock):
    entry = await _setup(hass, aioclient_mock, soc=50, voltage=400)
    await _poll(hass, aioclient_mock, entry, soc=50)
    assert hass.states.get("sensor.car_one_voltage").state == "unavailable"
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert _ids(hass, entry) == {"soc", "voltage"}
    await _poll(hass, aioclient_mock, entry, soc=50, voltage=401)
    assert hass.states.get("sensor.car_one_voltage").state == "401"


async def test_new_vehicle_appears_without_reload(hass, aioclient_mock):
    entry = await _setup(hass, aioclient_mock, soc=50)
    aioclient_mock.clear_requests()
    both = _vehicle(soc=50)["vehicles"] + [{"device": "car2", "name": "Car Two", "state": {"soc": 70}}]
    aioclient_mock.get(f"{URL}/api/ha/vehicles", json={"vehicles": both})
    await hass.data[DOMAIN][entry.entry_id][1].async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("sensor.car_two_state_of_charge").state == "70"


async def test_empty_entities_of_an_earlier_version_are_removed_once(hass, aioclient_mock):
    entry = MockConfigEntry(domain=DOMAIN, data=CFG)
    entry.add_to_hass(hass)
    reg = er.async_get(hass)
    for key in ("soc", "voltage", "operator"):
        reg.async_get_or_create("sensor", DOMAIN, f"{entry.entry_id}_car1_{key}", config_entry=entry)
    reg.async_get_or_create("sensor", DOMAIN, f"{entry.entry_id}_car2_soc", config_entry=entry)
    aioclient_mock.get(f"{URL}/api/ha/vehicles", json=_vehicle(soc=50))
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    left = {e.unique_id.removeprefix(entry.entry_id) for e in er.async_entries_for_config_entry(reg, entry.entry_id)}
    assert left == {"_car1_soc", "_car2_soc"} and entry.data["tidied"]


async def test_nothing_is_removed_while_idmate_has_no_values(hass, aioclient_mock):
    entry = MockConfigEntry(domain=DOMAIN, data=CFG)
    entry.add_to_hass(hass)
    er.async_get(hass).async_get_or_create("sensor", DOMAIN, f"{entry.entry_id}_car1_soc", config_entry=entry)
    aioclient_mock.get(f"{URL}/api/ha/vehicles", json=_vehicle())
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert _ids(hass, entry) == {"soc"} and "tidied" not in entry.data
