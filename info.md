# IDMate Telemetry

Bridge Home Assistant to [IDmate](https://github.com/IDmate-app/IDMate), in two
directions chosen from a menu:

- **Export: Home Assistant → IDmate** — choose the vehicle in IDmate, assign the
  sensors, done. Sends by distance, heading and heartbeat; values are queued while
  IDmate is not reachable; implausible positions are left out.
- **Import: IDmate → Home Assistant** — vehicles from IDmate as devices with
  sensors and a location tracker.

Add as many entries as you like. Everything is configured in the UI; no secrets
live in this repository. (Charge tracking lives in a Home Assistant automation
posting to IDmate's `/api/charge/reading`, not in this integration.)
