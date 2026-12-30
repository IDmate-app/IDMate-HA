# IDmate Connect — Home Assistant Integration

Bridge Home Assistant to [IDmate](https://github.com/IDmate-app/IDMate). The
integration works in two directions; you pick one from a menu when adding it,
and you can add as many entries as you like:

1. **Export: Home Assistant → IDmate** — choose the vehicle in IDmate, then
   assign the sensors. The values go straight to the IDmate server (HTTP,
   token); no broker and no encryption key needed.
2. **Import: IDmate → Home Assistant** — the reverse direction: pulls the latest
   state of vehicles from IDmate (e.g. the CAN/ESP32 loggers) and creates HA
   devices with sensors and a location tracker.

Use this when you already have a vehicle in Home Assistant (Tesla via TeslaMate,
the official Tesla integration, a Volkswagen/ID. integration, etc.) and want to
feed it into IDMate — or to bring IDMate's own logged vehicles back into HA.

> **Charge tracking** is intentionally **not** part of this integration — it is
> too setup-specific (which vehicle is charging, tariff/price logic). Use a Home
> Assistant automation that POSTs to IDMate's `/api/charge/reading` webhook
> instead; see `homeassistant/idmate_charge_tracker.yaml` in the IDMate repo.

## Security

The repository contains **no secrets**. Address and token are entered in the Home
Assistant UI and stored in HA's `.storage`. The token is generated in IDmate; it
can only write to vehicles set to *Home Assistant → IDmate* there, and each
vehicle goes one way only, so values never run in a circle. Within the LAN plain
HTTP is fine; from outside use the HTTPS address of your reverse proxy.

## Installation (HACS)

1. HACS → ⋮ → **Custom repositories**.
2. Add `https://github.com/IDmate-app/IDMate-HA`, category **Integration**.
3. Install **IDmate Connect**, then restart Home Assistant.
4. Settings → Devices & Services → **Add Integration** → *IDmate Connect*.

Formerly called *IDMate Telemetry*; the internal name `idmate_telemetry` is
unchanged, so existing entries keep working.

If HACS shows no version for an older installation, or reports
`custom_components/None/manifest.json`, its entry points to the earlier
repository: remove it in HACS only (choose *Ignore* when asked about the
configured integration, do not delete the integration itself), add the
repository above again, download it and restart Home Assistant.

### Manual installation

Copy `custom_components/idmate_telemetry/` into your HA `config/custom_components/`
and restart.

## Configuration

### First, in IDmate

**Settings → Interfaces → Home Assistant** (German UI: *Verwaltung →
Schnittstellen*): generate a token and choose the direction for each vehicle.

### Export: Home Assistant → IDmate

Requires IDmate 1.2.381 or newer.

1. **Connection** — address of the IDmate server (the LAN IP is enough) and the
   token. Asked once; further vehicles use the same connection.
2. **Vehicle** — the vehicle in IDmate. Optionally also pick the device of the
   car in Home Assistant: the sensors are then suggested from it.
3. **Sensors** — state of charge and speed are required; location
   (`device_tracker`), odometer, remaining range, power, outside temperature,
   energy content (kWh/Wh), auxiliary power (climate/heating, W/kW), cabin
   temperature and heading are optional. Units are detected from
   `unit_of_measurement` (`m`/`km`/`mi`, `W`/`kW`, `Wh`/`kWh`, `mph`).

Sensors and send intervals can be changed later with **Configure**. While IDmate
is not reachable the values are queued in memory and sent afterwards with their
original time.

If the vehicle is already sent over MQTT by this integration, choosing it here
switches that entry over and keeps its sensors. If another automation writes the
same vehicle to IDmate, turn it off, otherwise both sources mix.

**Implausible positions.** Some car integrations alternate between the live
position and an old one. Positions the car cannot have reached are left out; all
other values are still sent.

**Adaptive sending (GPS state machine).** Instead of a dumb fixed timer the
integration mirrors the ESP32 firmware: it *evaluates* every `interval` seconds
(default 10 s, the throttle floor — it never sends faster than this) and only sends
when a trigger fires:

- **Distance** — moved ≥ `min_distance` (default 100 m): dense points in town,
  sparse on the motorway.
- **Heading** — bearing (computed from GPS) changed ≥ `min_heading` (default 8°):
  captures curves. The computed bearing is also sent as the `hd` field.
- **Heartbeat** — at least every `max_interval` (default 60 s) while moving.

When the car stops it sends `still_points` standstill points (default 3, `v=0`)
to mark the real parking spot, then goes silent until it moves again. This keeps
the rate bounded by `interval` and produces a much finer track than fixed-interval
sampling without flooding InfluxDB. Charge tracking is handled separately by a
Home Assistant automation, so there is no charging entity here.

### Export over your own MQTT broker

Entries set up before version 1.5.0 keep working unchanged: AES-256-CBC encrypted
telegrams, byte-identical to the ESP32 firmware
([IDTelemetry](https://github.com/IDmate-app/IDTelemetry)), to the broker on the
LAN. New ones can be added while *Advanced mode* is on in your Home Assistant
profile; you then enter device name, broker IP and the server's `MQTT_AES_KEY`
by hand.

### Import: IDmate → Home Assistant

Enter the address and the token (see above) and the poll interval (default 30 s).

All exposed vehicles come through this one entry. Each becomes a **device** with
a **`device_tracker`** for the map and sensors for the values IDmate knows of it
(state of charge, speed, power, range, odometer, heading, voltage, current,
battery & outside temperature, logger battery, LTE signal, mobile operator).
Values follow the IDmate server's latest known state (refreshed every poll).

A sensor is created once IDmate has its value. Further values and vehicles exposed
later in IDmate appear by themselves. A sensor whose value goes missing later on
becomes unavailable.

## Requirements

- Home Assistant 2024.1+.
- An IDmate server (1.2.381 or newer for the export).
- `paho-mqtt` and `cryptography` ship with Home Assistant — no extra installs.

## License

[AGPL-3.0](LICENSE), matching the IDMate project.
