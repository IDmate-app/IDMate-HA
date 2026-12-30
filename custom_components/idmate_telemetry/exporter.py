"""Export: Home Assistant vehicle values to IDMate over HTTP.

Same send logic as the MQTT telemetry (distance / heading / heartbeat), but the
values go straight to the IDMate server (POST /api/ha/state, Bearer token), so
no broker and no AES key are needed. Rows stay queued while IDMate is not
reachable and are sent afterwards with their original time.
"""

from __future__ import annotations

from collections import deque
import logging

import aiohttp

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import CONF_DEVICE, CONF_TOKEN, CONF_URL
from .telemetry import IdmateTelemetry

_LOGGER = logging.getLogger(__name__)

QUEUE_ROWS = 5000  # a good half day of driving at one row every 10 s
BATCH_ROWS = 300


async def async_fetch_targets(hass: HomeAssistant, url: str, token: str):
    """Vehicles IDMate accepts values for: (list, None) or (None, error key)."""
    try:
        async with async_get_clientsession(hass).get(
            f"{url.rstrip('/')}/api/ha/targets",
            headers={"Authorization": f"Bearer {token}"},
            timeout=aiohttp.ClientTimeout(total=15),
            allow_redirects=False,
        ) as resp:
            if resp.status == 401 and _is_json(resp):
                # An IDMate without this endpoint answers 401 as well (login).
                body = await resp.json()
                known = isinstance(body, dict) and body.get("error") == "unauthorized"
                return None, "invalid_auth" if known else "server_too_old"
            if resp.status == 503 and _is_json(resp):
                return None, "not_configured"
            if resp.status == 404:
                return None, "server_too_old"
            if resp.status != 200 or not _is_json(resp):
                return None, "cannot_connect"
            data = await resp.json()
    except (aiohttp.ClientError, TimeoutError, ValueError):
        return None, "cannot_connect"
    vehicles = data.get("vehicles") if isinstance(data, dict) else None
    if not isinstance(vehicles, list):
        return None, "cannot_connect"
    return [v for v in vehicles if isinstance(v, dict) and v.get("device")], None


def _is_json(resp) -> bool:
    return resp.content_type == "application/json"


class IdmateExporter(IdmateTelemetry):
    """Queues the values of one vehicle and posts them to IDMate."""

    def __init__(self, hass: HomeAssistant, cfg: dict) -> None:
        super().__init__(hass, cfg)
        self._url = str(cfg[CONF_URL]).rstrip("/")
        self._token = cfg.get(CONF_TOKEN, "")
        self._rows: deque = deque(maxlen=QUEUE_ROWS)
        self._busy = False
        self._problem: str | None = None

    def start(self) -> None:
        """Nothing to connect."""

    def stop(self) -> None:
        """Nothing to disconnect."""

    def _send(self, values: dict, now: float, reason: str) -> None:
        self._rows.append({"ts": int(now), "v": values})

    async def async_flush(self) -> bool:
        """Send what is queued. Returns False when IDMate rejected the token."""
        if self._busy:
            return True
        self._busy = True
        try:
            while self._rows:
                rows = [self._rows[i] for i in range(min(BATCH_ROWS, len(self._rows)))]
                status = await self._post(rows)
                if status in (200, 400):  # 400: a repeat would fail as well
                    # By identity: a full queue may have dropped rows meanwhile.
                    sent = {id(r) for r in rows}
                    while self._rows and id(self._rows[0]) in sent:
                        self._rows.popleft()
                    self._note(None if status == 200 else "IDMate did not accept the values")
                    continue
                self._note(
                    {
                        0: "IDMate is not reachable",
                        401: "IDMate rejected the token",
                        403: "the vehicle is not set to 'Home Assistant → IDmate' in IDMate",
                    }.get(status, f"IDMate answered with status {status}")
                )
                return status != 401
            return True
        finally:
            self._busy = False

    async def _post(self, rows: list) -> int:
        try:
            async with async_get_clientsession(self.hass).post(
                f"{self._url}/api/ha/state",
                headers={"Authorization": f"Bearer {self._token}"},
                json={"device": self._cfg[CONF_DEVICE], "rows": rows},
                timeout=aiohttp.ClientTimeout(total=30),
                allow_redirects=False,
            ) as resp:
                return resp.status
        except (aiohttp.ClientError, TimeoutError):
            return 0

    def _note(self, problem: str | None) -> None:
        """Log a problem once, and once that it is over."""
        if problem == self._problem:
            return
        if problem:
            _LOGGER.warning("Export of '%s': %s", self._cfg[CONF_DEVICE], problem)
        else:
            _LOGGER.info("Export of '%s' works again", self._cfg[CONF_DEVICE])
        self._problem = problem
