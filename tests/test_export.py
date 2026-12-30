"""Export to IDMate: setup flow, sending, queue, position guard, old entries."""

from datetime import timedelta
from unittest.mock import patch

from homeassistant import config_entries
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.idmate_telemetry import telemetry
from custom_components.idmate_telemetry.const import DOMAIN
from custom_components.idmate_telemetry.exporter import IdmateExporter
from custom_components.idmate_telemetry.position import PositionGuard

URL = "http://192.0.2.10:3004"
TARGETS = {"vehicles": [
    {"device": "car1", "name": "Car One", "plate": "AA 1"},
    {"device": "car2", "name": "Car Two", "plate": "AA 2"},
]}
JSON = {"Content-Type": "application/json"}
HTTP = {"mode": "telemetry", "url": URL, "token": "tok", "device": "car1",
        "soc_entity": "sensor.x_soc", "speed_entity": "sensor.x_speed", "location_entity": "device_tracker.x"}
MQTT = {"mode": "telemetry", "host": "192.0.2.11", "port": 1883, "aes_key": "00" * 32, "device": "car1",
        "soc_entity": "sensor.old_soc", "speed_entity": "sensor.old_speed", "interval": 7}


async def _start(hass, choice, **context):
    flow = hass.config_entries.flow
    res = await flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER, **context})
    menu = res["menu_options"]
    return menu, await flow.async_configure(res["flow_id"], {"next_step_id": choice})


def _car(hass):
    """A car as another integration would register it."""
    entry = MockConfigEntry(domain="othercar")
    entry.add_to_hass(hass)
    dev = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, identifiers={("othercar", "1")})
    reg = er.async_get(hass)
    for name, unit in (("charge_limit", "%"), ("usable_battery_level", "%"), ("battery_level", "%"),
                       ("speed", "km/h"), ("odometer", "km"), ("est_battery_range", "km"),
                       ("charger_power", "kW"), ("power", "kW"), ("outside_temp", "°C"), ("inside_temp", "°C"),
                       ("heading", "°")):
        ent = reg.async_get_or_create("sensor", "othercar", name, suggested_object_id=f"x_{name}",
                                      device_id=dev.id, config_entry=entry, unit_of_measurement=unit)
        hass.states.async_set(ent.entity_id, "1", {"unit_of_measurement": unit})
    reg.async_get_or_create("device_tracker", "othercar", "pos", suggested_object_id="x", device_id=dev.id,
                            config_entry=entry)
    return dev


def _suggestions(form):
    return {str(k): (k.description or {}).get("suggested_value") for k in form["data_schema"].schema}


async def test_export_flow_vehicle_then_sensors(hass, aioclient_mock):
    aioclient_mock.get(f"{URL}/api/ha/targets", json=TARGETS, headers=JSON)
    dev = _car(hass)
    menu, form = await _start(hass, "export_vehicle")
    assert menu == ["export_vehicle", "import_vehicles"] and form["step_id"] == "export_vehicle"
    flow = hass.config_entries.flow
    form = await flow.async_configure(form["flow_id"], {"url": "192.0.2.10", "token": " tok "})
    assert form["step_id"] == "vehicle"
    form = await flow.async_configure(form["flow_id"], {"device": "car1", "source_device": dev.id})
    assert form["step_id"] == "sensors" and form["description_placeholders"] == {"vehicle": "Car One"}
    s = _suggestions(form)
    assert s["soc_entity"] == "sensor.x_battery_level" and s["speed_entity"] == "sensor.x_speed"
    assert s["power_entity"] == "sensor.x_power" and s["location_entity"] == "device_tracker.x"
    assert s["ext_temp_entity"] == "sensor.x_outside_temp" and s["cabin_temp_entity"] == "sensor.x_inside_temp"
    assert s["range_entity"] == "sensor.x_est_battery_range" and s["hvac_entity"] is None
    done = await flow.async_configure(form["flow_id"], {k: v for k, v in s.items() if v})
    assert done["type"] == "create_entry" and done["title"] == "Export: Car One"
    assert done["data"]["url"] == URL and done["data"]["token"] == "tok" and done["data"]["device"] == "car1"
    await hass.async_block_till_done()

    # The second vehicle: no server step, and car1 is not offered again.
    _, form = await _start(hass, "export_vehicle")
    assert form["step_id"] == "vehicle"
    field = next(v for k, v in form["data_schema"].schema.items() if k == "device")
    assert [o["value"] for o in field.config["options"]] == ["car2"]
    await hass.config_entries.async_unload(done["result"].entry_id)


async def test_export_flow_errors(hass, aioclient_mock):
    for status, body, want in ((401, {"error": "unauthorized"}, "invalid_auth"),
                               (401, {"error": "Not logged in"}, "server_too_old"),
                               (404, {}, "server_too_old"), (503, {"error": "not_configured"}, "not_configured"),
                               (500, {}, "cannot_connect")):
        aioclient_mock.clear_requests()
        aioclient_mock.get(f"{URL}/api/ha/targets", status=status, json=body, headers=JSON)
        _, form = await _start(hass, "export_vehicle")
        res = await hass.config_entries.flow.async_configure(form["flow_id"], {"url": URL, "token": "t"})
        assert res["errors"] == {"base": want}
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{URL}/api/ha/targets", json={"vehicles": []}, headers=JSON)
    res = await hass.config_entries.flow.async_configure(form["flow_id"], {"url": URL, "token": "t"})
    assert res["type"] == "abort" and res["reason"] == "no_vehicles"


async def test_mqtt_entry_keeps_running_and_can_switch(hass, aioclient_mock):
    aioclient_mock.get(f"{URL}/api/ha/targets", json=TARGETS, headers=JSON)
    entry = MockConfigEntry(domain=DOMAIN, data=MQTT, options={"soc_entity": "sensor.new_soc"},
                            unique_id=f"{DOMAIN}_tele_car1")
    entry.add_to_hass(hass)
    with patch("paho.mqtt.client.Client") as client:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert client.return_value.connect_async.call_args[0] == ("192.0.2.11", 1883)
        menu, form = await _start(hass, "export_vehicle", show_advanced_options=True)
        assert menu[-1] == "telemetry"
        flow = hass.config_entries.flow
        form = await flow.async_configure(form["flow_id"], {"url": URL, "token": "tok"})
        form = await flow.async_configure(form["flow_id"], {"device": "car1"})
        s = _suggestions(form)
        assert s["soc_entity"] == "sensor.new_soc" and s["speed_entity"] == "sensor.old_speed"
        res = await flow.async_configure(form["flow_id"], {k: v for k, v in s.items() if v})
        await hass.async_block_till_done()
        assert res["reason"] == "switched" and client.return_value.disconnect.called
    assert len(hass.config_entries.async_entries(DOMAIN)) == 1
    assert entry.data["url"] == URL and "aes_key" not in entry.data and entry.data["interval"] == 7
    assert entry.options == {}
    await hass.config_entries.async_unload(entry.entry_id)


def _drive(hass, lat, speed=50, soc="80"):
    hass.states.async_set("sensor.x_soc", soc, {"unit_of_measurement": "%"})
    hass.states.async_set("sensor.x_speed", str(speed), {"unit_of_measurement": "km/h"})
    hass.states.async_set("device_tracker.x", "not_home", {"latitude": lat, "longitude": 10.0})


async def test_sends_on_timer_and_asks_for_token(hass, aioclient_mock):
    aioclient_mock.post(f"{URL}/api/ha/state", json={"ok": True}, headers=JSON)
    entry = MockConfigEntry(domain=DOMAIN, data=HTTP)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    _drive(hass, 50.0)
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=11))
    await hass.async_block_till_done()
    _, _, body, headers = aioclient_mock.mock_calls[0]
    assert headers["Authorization"] == "Bearer tok" and body["device"] == "car1"
    assert body["rows"][0]["v"] == {"s": 80.0, "v": 50.0, "pk": 0, "la": 50.0, "lo": 10.0}

    aioclient_mock.clear_requests()
    aioclient_mock.post(f"{URL}/api/ha/state", status=401, json={}, headers=JSON)
    aioclient_mock.get(f"{URL}/api/ha/targets", json=TARGETS, headers=JSON)
    _drive(hass, 50.002)
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=22))
    await hass.async_block_till_done()
    flows = hass.config_entries.flow.async_progress()
    assert [f["step_id"] for f in flows] == ["reauth_confirm"]
    res = await hass.config_entries.flow.async_configure(flows[0]["flow_id"], {"token": "neu"})
    await hass.async_block_till_done()
    assert res["reason"] == "reauth_successful" and entry.data["token"] == "neu"
    await hass.config_entries.async_unload(entry.entry_id)


async def test_queue_survives_outage(hass, aioclient_mock):
    exp = IdmateExporter(hass, HTTP)
    aioclient_mock.post(f"{URL}/api/ha/state", status=503, json={}, headers=JSON)
    for i in range(650):
        exp._send({"s": 50, "v": i}, 1_800_000_000 + i, "distance")
    assert await exp.async_flush() and len(exp._rows) == 650
    aioclient_mock.clear_requests()
    aioclient_mock.post(f"{URL}/api/ha/state", json={"ok": True}, headers=JSON)
    assert await exp.async_flush() and not exp._rows
    sent = [r["v"]["v"] for c in aioclient_mock.mock_calls for r in c[2]["rows"]]
    assert sent == list(range(650)) and len(aioclient_mock.mock_calls) == 3


async def test_options_can_clear_a_sensor(hass):
    entry = MockConfigEntry(domain=DOMAIN, data={**HTTP, "power_entity": "sensor.p"})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    form = await hass.config_entries.options.async_init(entry.entry_id)
    res = await hass.config_entries.options.async_configure(
        form["flow_id"], {"soc_entity": "sensor.x_soc", "speed_entity": "sensor.x_speed"})
    await hass.async_block_till_done()
    assert res["type"] == "create_entry" and {**entry.data, **entry.options}["power_entity"] is None
    await hass.config_entries.async_unload(entry.entry_id)


async def test_jump_back_is_not_sent(hass):
    exp = IdmateExporter(hass, {**HTTP, "max_interval": 5})
    now = [1_800_000_000.0]
    with patch.object(telemetry.time, "time", lambda: now[0]):
        for i in range(20):
            now[0] += 10
            _drive(hass, 50.0 if i % 5 == 4 else 51.0 + i * 0.001)   # 50.0 = frozen point, 111 km away
            exp.tick()
    rows = [r["v"] for r in exp._rows]
    assert len(rows) == 20 and [i for i, v in enumerate(rows) if "la" not in v] == [4, 9, 14, 19]
    assert all(v["s"] == 80 for v in rows)


def test_guard_start_at_frozen_point_every_second_time():
    """The frozen point came first, then every other one: the real track wins."""
    g, t, ok = PositionGuard(), 0, []
    assert g.accept(50.0, 10.0, t, 50)
    for i in range(10):
        t += 10
        ok.append(g.accept(51.0 + i * 0.002, 10.0, t, 50))
        t += 10
        ok.append(g.accept(50.0, 10.0, t, 50))
    assert ok[0] is False and all(ok[2::2]) and not any(ok[3::2])


def test_guard_accepts_real_changes():
    g = PositionGuard()
    assert g.accept(50.0, 10.0, 0, 0)
    assert not g.accept(52.0, 10.0, 60, 0)            # moved while HA saw no driving
    assert not g.accept(52.0, 10.0, 200, 0)
    assert g.accept(52.0, 10.0, 400, 0)               # still there after five minutes
    assert g.accept(52.03, 10.0, 460, 130)            # motorway, 3.3 km in a minute


async def test_old_and_new_side_by_side(hass, aioclient_mock):
    """One vehicle still over MQTT, one straight to IDMate, plus an import."""
    aioclient_mock.post(f"{URL}/api/ha/state", json={"ok": True}, headers=JSON)
    aioclient_mock.get(f"{URL}/api/ha/vehicles", headers=JSON, json={"vehicles": [
        {"device": "car3", "name": "Car Three", "plate": "AA 3", "state": {"soc": 70}}]})
    old = MockConfigEntry(domain=DOMAIN, data={**MQTT, "soc_entity": "sensor.x_soc", "speed_entity": "sensor.x_speed"})
    new = MockConfigEntry(domain=DOMAIN, data={**HTTP, "device": "car2"})
    imp = MockConfigEntry(domain=DOMAIN, data={"mode": "import", "import_url": URL, "import_token": "tok",
                                              "import_interval": 30})
    with patch("paho.mqtt.client.Client") as client:
        for e in (old, new, imp):
            e.add_to_hass(hass)
        assert await hass.config_entries.async_setup(old.entry_id)
        await hass.async_block_till_done()
        assert {e.state.value for e in (old, new, imp)} == {"loaded"}
        assert "70" in [s.state for s in hass.states.async_all("sensor")]      # imported
        _drive(hass, 50.0)
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=11))
        await hass.async_block_till_done(wait_background_tasks=True)
        assert client.return_value.publish.call_args[0][0] == "tele/car1/data"
        posts = [c for c in aioclient_mock.mock_calls if c[0] == "POST"]
        assert {c[2]["device"] for c in posts} == {"car2"}
        for e in (old, new, imp):
            assert await hass.config_entries.async_unload(e.entry_id)
