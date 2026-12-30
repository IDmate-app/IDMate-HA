"""Config + options flow for IDMate (export to and import from IDMate)."""

from __future__ import annotations

from typing import Any

import aiohttp
import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import (
    CONF_AES_KEY,
    CONF_DEVICE,
    CONF_EXT_TEMP,
    CONF_SOE,
    CONF_HVAC,
    CONF_CABIN_TEMP,
    CONF_HEADING,
    CONF_HOST,
    CONF_IMPORT_INTERVAL,
    CONF_IMPORT_TOKEN,
    CONF_IMPORT_URL,
    CONF_INTERVAL,
    CONF_LOCATION,
    CONF_MAX_INTERVAL,
    CONF_MIN_DISTANCE,
    CONF_MIN_HEADING,
    CONF_MODE,
    CONF_ODOMETER,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_POWER,
    CONF_RANGE,
    CONF_SOC,
    CONF_STILL_POINTS,
    CONF_SOURCE_DEVICE,
    CONF_SPEED,
    CONF_TLS,
    CONF_TLS_INSECURE,
    CONF_TOKEN,
    CONF_URL,
    CONF_USERNAME,
    DEFAULT_IMPORT_INTERVAL,
    DEFAULT_INTERVAL,
    DEFAULT_MAX_INTERVAL,
    DEFAULT_MIN_DISTANCE,
    DEFAULT_MIN_HEADING,
    DEFAULT_STILL_POINTS,
    DEFAULT_PORT,
    DEFAULT_TLS,
    DEFAULT_TLS_INSECURE,
    DOMAIN,
    MODE_IMPORT,
    MODE_TELEMETRY,
)
from .exporter import async_fetch_targets
from .suggest import suggest_entities

MENU_EXPORT = "export_vehicle"
MENU_IMPORT = "import_vehicles"  # menu/step id (avoid HA's reserved 'import' step)

_TEXT = selector.TextSelector()
_PASSWORD = selector.TextSelector(
    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
)


def _int_field(lo: int, hi: int, unit: str):
    return vol.All(
        selector.NumberSelector(
            selector.NumberSelectorConfig(
                min=lo, max=hi, unit_of_measurement=unit,
                mode=selector.NumberSelectorMode.BOX,
            )
        ),
        vol.Coerce(int),
    )


def _timing_fields(d: dict) -> dict:
    """Adaptive-sender timing/threshold fields (shared by config + options)."""
    return {
        vol.Required(
            CONF_INTERVAL, default=d.get(CONF_INTERVAL, DEFAULT_INTERVAL)
        ): _int_field(2, 3600, "s"),
        vol.Required(
            CONF_MAX_INTERVAL, default=d.get(CONF_MAX_INTERVAL, DEFAULT_MAX_INTERVAL)
        ): _int_field(5, 3600, "s"),
        vol.Required(
            CONF_MIN_DISTANCE, default=d.get(CONF_MIN_DISTANCE, DEFAULT_MIN_DISTANCE)
        ): _int_field(0, 10000, "m"),
        vol.Required(
            CONF_MIN_HEADING, default=d.get(CONF_MIN_HEADING, DEFAULT_MIN_HEADING)
        ): _int_field(0, 180, "°"),
        vol.Required(
            CONF_STILL_POINTS, default=d.get(CONF_STILL_POINTS, DEFAULT_STILL_POINTS)
        ): _int_field(0, 10, ""),
    }


def _entity(domain: str):
    return selector.EntitySelector(selector.EntitySelectorConfig(domain=domain))


def _opt(fields: dict, key: str, sel, defaults: dict, *, required: bool = False):
    # Suggested, not default: a default would come back when the field is cleared.
    marker = vol.Required if required else vol.Optional
    value = defaults.get(key)
    hint = {"suggested_value": value} if value not in (None, "") else None
    fields[marker(key, description=hint)] = sel


# ── schemas ──────────────────────────────────────────────────
def _connection_schema(d: dict[str, Any]) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_DEVICE, default=d.get(CONF_DEVICE, "")): _TEXT,
            vol.Required(CONF_HOST, default=d.get(CONF_HOST, "")): _TEXT,
            vol.Required(CONF_PORT, default=d.get(CONF_PORT, DEFAULT_PORT)): vol.All(
                selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=1, max=65535, mode=selector.NumberSelectorMode.BOX
                    )
                ),
                vol.Coerce(int),
            ),
            vol.Optional(CONF_USERNAME, default=d.get(CONF_USERNAME, "")): _TEXT,
            vol.Optional(CONF_PASSWORD, default=d.get(CONF_PASSWORD, "")): _PASSWORD,
            vol.Required(CONF_AES_KEY, default=d.get(CONF_AES_KEY, "")): _PASSWORD,
            vol.Required(CONF_TLS, default=d.get(CONF_TLS, DEFAULT_TLS)): bool,
            vol.Required(
                CONF_TLS_INSECURE, default=d.get(CONF_TLS_INSECURE, DEFAULT_TLS_INSECURE)
            ): bool,
            **_timing_fields(d),
        }
    )


# (key, entity domain, required), in the order of the form
_ENTITIES = [
    (CONF_SOC, "sensor", True),
    (CONF_SPEED, "sensor", True),
    (CONF_LOCATION, "device_tracker", False),
    (CONF_ODOMETER, "sensor", False),
    (CONF_RANGE, "sensor", False),
    (CONF_POWER, "sensor", False),
    (CONF_EXT_TEMP, "sensor", False),
    (CONF_SOE, "sensor", False),
    (CONF_HVAC, "sensor", False),
    (CONF_CABIN_TEMP, "sensor", False),
    (CONF_HEADING, "sensor", False),
]


def _entities_schema(d: dict[str, Any]) -> vol.Schema:
    fields: dict = {}
    for key, domain, required in _ENTITIES:
        _opt(fields, key, _entity(domain), d, required=required)
    return vol.Schema(fields)


def _server_schema(d: dict[str, Any]) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_URL, default=d.get(CONF_URL, "")): _TEXT,
            vol.Required(CONF_TOKEN, default=d.get(CONF_TOKEN, "")): _PASSWORD,
        }
    )


def _import_schema(d: dict[str, Any]) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_IMPORT_URL, default=d.get(CONF_IMPORT_URL, "")): _TEXT,
            vol.Required(CONF_IMPORT_TOKEN, default=d.get(CONF_IMPORT_TOKEN, "")): _PASSWORD,
            vol.Required(
                CONF_IMPORT_INTERVAL,
                default=d.get(CONF_IMPORT_INTERVAL, DEFAULT_IMPORT_INTERVAL),
            ): _int_field(10, 3600, "s"),
        }
    )


def _validate_aes_key(value: str) -> str | None:
    value = (value or "").strip()
    if len(value) != 64:
        return "aes_key_length"
    try:
        bytes.fromhex(value)
    except ValueError:
        return "aes_key_hex"
    return None


def _normalize_url(raw: str) -> str:
    """Make a forgiving URL: bare IP -> http://IP:3004. Adds scheme + the
    default port so the user only has to type the LAN IP."""
    raw = (raw or "").strip().rstrip("/")
    if not raw:
        return raw
    if "://" not in raw:
        raw = "http://" + raw
    scheme, _, rest = raw.partition("://")
    host = rest.split("/", 1)[0]
    path = rest[len(host):]
    # Default the IDMate port only for plain http (the LAN case); leave https
    # (reverse-proxy/domain on 443) untouched.
    if ":" not in host and scheme == "http":
        host = f"{host}:3004"
    return f"{scheme}://{host}{path}"


async def _validate_import(hass, url: str, token: str) -> str | None:
    """Probe the IDMate export API. Returns an error key, or None on success."""
    url = (url or "").rstrip("/")
    session = async_get_clientsession(hass)
    try:
        async with session.get(
            f"{url}/api/ha/vehicles",
            headers={"Authorization": f"Bearer {token}"},
            timeout=15,
        ) as resp:
            if resp.status in (401, 403):
                return "invalid_auth"
            if resp.status == 503:
                return "not_configured"
            if resp.status >= 400:
                return "cannot_connect"
    except (aiohttp.ClientError, TimeoutError):
        return "cannot_connect"
    return None


# ── config flow ──────────────────────────────────────────────
class IdmateTelemetryConfigFlow(ConfigFlow, domain=DOMAIN):
    """Menu → export (server → vehicle → sensors) or import (server)."""

    VERSION = 1

    def __init__(self) -> None:
        self._connection: dict[str, Any] = {}
        self._targets: list[dict[str, Any]] = []
        self._suggested: dict[str, Any] = {}
        self._title = ""

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        options = [MENU_EXPORT, MENU_IMPORT]
        if self.show_advanced_options:
            options.append(MODE_TELEMETRY)  # own MQTT broker, by hand
        return self.async_show_menu(step_id="user", menu_options=options)

    # ----- export: Home Assistant -> IDMate -----
    def _known_servers(self) -> list[tuple[str, str]]:
        """Address and token of the entries set up before, without repeats."""
        found = []
        for entry in self._async_current_entries():
            cfg = {**entry.data, **entry.options}
            for url, token in ((CONF_URL, CONF_TOKEN), (CONF_IMPORT_URL, CONF_IMPORT_TOKEN)):
                pair = (cfg.get(url), cfg.get(token))
                if all(pair) and pair not in found:
                    found.append(pair)
        return found

    async def async_step_export_vehicle(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Server address and token; skipped when an entry already has them."""
        errors: dict[str, str] = {}
        tries = self._known_servers()
        if user_input is not None:
            url = _normalize_url(user_input[CONF_URL])
            user_input[CONF_URL] = url
            tries = [(url, user_input[CONF_TOKEN].strip())]
        for url, token in tries:
            targets, err = await async_fetch_targets(self.hass, url, token)
            if err:
                if user_input is not None:
                    errors["base"] = err
                continue
            self._connection = {CONF_URL: url, CONF_TOKEN: token}
            self._targets = targets
            return await self.async_step_vehicle()
        known = {CONF_URL: tries[0][0], CONF_TOKEN: tries[0][1]} if tries else {}
        return self.async_show_form(
            step_id=MENU_EXPORT,
            data_schema=_server_schema(user_input or known),
            errors=errors,
        )

    def _entry_for(self, device: str) -> ConfigEntry | None:
        """The entry that already sends this vehicle, over HTTP or MQTT."""
        for entry in self._async_current_entries():
            if entry.data.get(CONF_MODE) != MODE_IMPORT and entry.data.get(CONF_DEVICE) == device:
                return entry
        return None

    async def async_step_vehicle(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Which IDMate vehicle, and which HA device its values come from."""
        if user_input is not None:
            device = user_input[CONF_DEVICE]
            target = next(v for v in self._targets if v["device"] == device)
            self._title = target.get("name") or device
            self._connection[CONF_DEVICE] = device
            self._suggested = suggest_entities(self.hass, user_input.get(CONF_SOURCE_DEVICE))
            entry = self._entry_for(device)
            if entry is not None:  # keep what was mapped for MQTT
                self._suggested.update(
                    {k: v for k, v in {**entry.data, **entry.options}.items() if v not in (None, "")}
                )
            return await self.async_step_sensors()

        free = []
        for v in self._targets:
            entry = self._entry_for(v["device"])
            if entry is None or not entry.data.get(CONF_URL):
                free.append(v)
        if not free:
            return self.async_abort(reason="all_exported" if self._targets else "no_vehicles")
        options = []
        for v in free:
            name, plate = v.get("name") or v["device"], v.get("plate")
            label = f"{name} ({plate})" if plate and plate != name else name
            options.append(selector.SelectOptionDict(value=v["device"], label=label))
        return self.async_show_form(
            step_id="vehicle",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_DEVICE, default=free[0]["device"]): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=options, mode=selector.SelectSelectorMode.LIST
                        )
                    ),
                    vol.Optional(CONF_SOURCE_DEVICE): selector.DeviceSelector(
                        selector.DeviceSelectorConfig(
                            entity=[selector.EntityFilterSelectorConfig(domain="sensor")]
                        )
                    ),
                }
            ),
        )

    async def async_step_sensors(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Which entity holds which value."""
        if user_input is None:
            return self.async_show_form(
                step_id="sensors",
                data_schema=_entities_schema(self._suggested),
                description_placeholders={"vehicle": self._title},
            )
        device = self._connection[CONF_DEVICE]
        title = f"Export: {self._title}"
        data = {CONF_MODE: MODE_TELEMETRY, **self._connection, **user_input}
        entry = self._entry_for(device)
        if entry is not None:  # was MQTT: switch over instead of sending twice
            old = {**entry.data, **entry.options}
            keep = (CONF_INTERVAL, CONF_MAX_INTERVAL, CONF_MIN_DISTANCE, CONF_MIN_HEADING, CONF_STILL_POINTS)
            data.update({k: old[k] for k in keep if k in old})
            self.hass.config_entries.async_update_entry(entry, title=title, data=data, options={})
            await self.hass.config_entries.async_reload(entry.entry_id)
            return self.async_abort(reason="switched")
        await self.async_set_unique_id(f"{DOMAIN}_tele_{device}")
        self._abort_if_unique_id_configured()
        return self.async_create_entry(title=title, data=data)

    # ----- new token (IDMate rejected the stored one) -----
    async def async_step_reauth(self, entry_data) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        entry = self.hass.config_entries.async_get_entry(self.context["entry_id"])
        is_import = entry.data.get(CONF_MODE) == MODE_IMPORT
        url = entry.data[CONF_IMPORT_URL if is_import else CONF_URL]
        errors: dict[str, str] = {}
        if user_input is not None:
            token = user_input[CONF_TOKEN].strip()
            if is_import:
                err = await _validate_import(self.hass, url, token)
            else:
                _, err = await async_fetch_targets(self.hass, url, token)
            if not err:
                # One token per server: renew it in all entries of this server.
                for other in self._async_current_entries():
                    for u, t in ((CONF_URL, CONF_TOKEN), (CONF_IMPORT_URL, CONF_IMPORT_TOKEN)):
                        if other.data.get(u) == url:
                            self.hass.config_entries.async_update_entry(
                                other, data={**other.data, t: token}
                            )
                            self.hass.async_create_task(
                                self.hass.config_entries.async_reload(other.entry_id)
                            )
                return self.async_abort(reason="reauth_successful")
            errors["base"] = err
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_TOKEN): _PASSWORD}),
            errors=errors,
            description_placeholders={"url": url},
        )

    # ----- MQTT by hand (advanced mode) -----
    async def async_step_telemetry(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            err = _validate_aes_key(user_input.get(CONF_AES_KEY, ""))
            if err:
                errors[CONF_AES_KEY] = err
            else:
                device = user_input[CONF_DEVICE].strip()
                await self.async_set_unique_id(f"{DOMAIN}_tele_{device}")
                self._abort_if_unique_id_configured()
                user_input[CONF_DEVICE] = device
                user_input[CONF_AES_KEY] = user_input[CONF_AES_KEY].strip()
                self._connection = user_input
                return await self.async_step_entities()

        return self.async_show_form(
            step_id="telemetry",
            data_schema=_connection_schema(user_input or {}),
            errors=errors,
        )

    async def async_step_entities(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            data = {CONF_MODE: MODE_TELEMETRY, **self._connection, **user_input}
            return self.async_create_entry(
                title=self._connection[CONF_DEVICE], data=data
            )
        return self.async_show_form(
            step_id="entities", data_schema=_entities_schema({})
        )

    # ----- import IDMate vehicles -----
    async def async_step_import_vehicles(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            url = _normalize_url(user_input.get(CONF_IMPORT_URL, ""))
            user_input[CONF_IMPORT_URL] = url
            err = await _validate_import(
                self.hass, url, user_input.get(CONF_IMPORT_TOKEN, "")
            )
            if err:
                errors["base"] = err
            else:
                await self.async_set_unique_id(f"{DOMAIN}_import_{url}")
                self._abort_if_unique_id_configured()
                data = {CONF_MODE: MODE_IMPORT, **user_input}
                return self.async_create_entry(title=f"Import: {url}", data=data)

        return self.async_show_form(
            step_id=MENU_IMPORT,
            data_schema=_import_schema(user_input or {}),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(entry: ConfigEntry) -> OptionsFlow:
        return IdmateTelemetryOptionsFlow(entry)


# ── options flow ─────────────────────────────────────────────
class IdmateTelemetryOptionsFlow(OptionsFlow):
    """Edit entity mapping (+ interval for telemetry) after setup."""

    def __init__(self, entry: ConfigEntry) -> None:
        self._entry = entry

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        current = {**self._entry.data, **self._entry.options}
        if user_input is not None:
            if current.get(CONF_MODE) != MODE_IMPORT:
                # Options lie over data: a cleared field has to be stored as empty.
                user_input = {**{key: None for key, _, _ in _ENTITIES}, **user_input}
            return self.async_create_entry(title="", data=user_input)

        if current.get(CONF_MODE) == MODE_IMPORT:
            schema = vol.Schema(
                {
                    vol.Required(
                        CONF_IMPORT_INTERVAL,
                        default=current.get(CONF_IMPORT_INTERVAL, DEFAULT_IMPORT_INTERVAL),
                    ): _int_field(10, 3600, "s")
                }
            )
        else:
            schema = _entities_schema(current).extend(_timing_fields(current))
        return self.async_show_form(step_id="init", data_schema=schema)
