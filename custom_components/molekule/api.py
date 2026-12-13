"""Asynchronous client for the Molekule cloud API."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
import logging
import time
from typing import Any

from aiohttp import ClientError, ClientSession, ClientTimeout

from .const import (
    API_BASE_URL,
    API_TIMEOUT,
    API_VERSION,
    COGNITO_CLIENT_ID,
    COGNITO_USER_POOL_ID,
    DEFAULT_CAPABILITIES,
    MODE_OFF,
    MODE_SMART,
    MODEL_CAPABILITIES,
    TOKEN_LIFETIME,
    Capabilities,
)

_LOGGER = logging.getLogger(__name__)

_INVALID_AUTH_CODES = {
    "NotAuthorizedException",
    "UserNotFoundException",
    "UserNotConfirmedException",
    "PasswordResetRequiredException",
    "InvalidParameterException",
}

# Sensor types returned by the sensordata endpoint.
SENSOR_TYPES = ("PM2_5", "PM10", "TVOC", "CO2", "RH")


class MolekuleError(Exception):
    """Base error for the Molekule API."""


class MolekuleAuthError(MolekuleError):
    """The credentials were rejected."""


class MolekuleConnectionError(MolekuleError):
    """The Molekule cloud could not be reached or returned an error."""


def _as_bool(value: Any) -> bool:
    """Parse the API's loosely typed booleans ("true", "1", 1, True)."""
    if isinstance(value, str):
        return value.strip().lower() in ("true", "1", "on", "yes")
    return bool(value)


def _as_int(value: Any) -> int | None:
    """Parse the API's numbers, which are frequently sent as strings."""
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


@dataclass(slots=True)
class MolekuleDevice:
    """State of one purifier."""

    serial_number: str
    name: str
    model: str | None
    firmware_version: str | None
    mac_address: str | None
    capabilities: Capabilities
    online: bool
    mode: str | None
    fan_speed: int | None
    filter_life: int | None
    aqi: str | None
    silent: bool
    air_quality: dict[str, float] = field(default_factory=dict)
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def is_on(self) -> bool:
        """Return whether the purifier is running."""
        return self.mode is not None and self.mode != MODE_OFF

    @property
    def is_smart(self) -> bool:
        """Return whether Auto Protect (smart mode) is active."""
        return self.mode == MODE_SMART

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> MolekuleDevice:
        """Build a device from an entry of the device list response."""
        model = data.get("model")
        sub_product = data.get("subProduct")
        if not model and isinstance(sub_product, dict):
            model = sub_product.get("name")
        aqi = data.get("aqi")
        mode = data.get("mode")
        return cls(
            serial_number=str(data["serialNumber"]),
            name=data.get("name") or model or str(data["serialNumber"]),
            model=model,
            firmware_version=data.get("firmwareVersion"),
            mac_address=data.get("macAddress"),
            capabilities=MODEL_CAPABILITIES.get(model or "", DEFAULT_CAPABILITIES),
            online=_as_bool(data.get("online", True)),
            mode=mode.lower() if isinstance(mode, str) else None,
            fan_speed=_as_int(data.get("fanspeed", data.get("fanSpeed"))),
            filter_life=_as_int(data.get("pecoFilter")),
            aqi=aqi.lower() if isinstance(aqi, str) and aqi else None,
            silent=_as_bool(data.get("silent", False)),
            raw=data,
        )


def parse_sensor_data(payload: Any) -> dict[str, float]:
    """Extract the newest valid reading of each type from a sensordata response."""
    readings: dict[str, float] = {}
    if not isinstance(payload, dict):
        return readings
    for series in payload.get("sensorData") or []:
        if not isinstance(series, dict):
            continue
        kind = series.get("type")
        for point in reversed(series.get("sensorDataValue") or []):
            value = point.get("v") if isinstance(point, dict) else None
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                continue
            if value == -1:  # the API's "no reading" marker
                continue
            readings[kind] = value
            break
    return readings


class MolekuleAuth:
    """AWS Cognito sign-in for a Molekule account.

    pycognito is synchronous, so every call into it runs in an executor.
    """

    def __init__(
        self,
        username: str,
        password: str,
        run_in_executor: Callable[..., Awaitable[Any]],
    ) -> None:
        """Initialize."""
        self._username = username
        self._password = password
        self._run = run_in_executor
        self._cognito: Any = None
        self._authenticated_at = 0.0
        self._lock = asyncio.Lock()

    @property
    def tokens(self) -> tuple[str | None, str | None]:
        """Return the (access, id) tokens."""
        if self._cognito is None:
            return None, None
        return self._cognito.access_token, self._cognito.id_token

    def _authenticate(self) -> None:
        # Imported here: pycognito pulls in boto3, which is slow to import.
        from pycognito import Cognito  # noqa: PLC0415

        cognito = Cognito(
            COGNITO_USER_POOL_ID, COGNITO_CLIENT_ID, username=self._username
        )
        cognito.authenticate(password=self._password)
        self._cognito = cognito

    def _renew(self) -> None:
        self._cognito.renew_access_token()

    async def async_login(self) -> None:
        """Sign in with the username and password."""
        try:
            await self._run(self._authenticate)
        except Exception as err:
            raise _translate_cognito_error(err) from err
        self._authenticated_at = time.monotonic()

    async def async_ensure_valid(self, force: bool = False) -> None:
        """Make sure usable tokens are available, renewing them if needed."""
        async with self._lock:
            if self._cognito is None:
                await self.async_login()
                return
            if not force and time.monotonic() - self._authenticated_at < TOKEN_LIFETIME:
                return
            try:
                await self._run(self._renew)
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Token renewal failed (%s); signing in again", err)
                await self.async_login()
            else:
                self._authenticated_at = time.monotonic()


def _translate_cognito_error(err: Exception) -> MolekuleError:
    """Map a pycognito/botocore exception onto our own errors."""
    response = getattr(err, "response", None)
    if isinstance(response, dict):
        code = response.get("Error", {}).get("Code")
        if code in _INVALID_AUTH_CODES:
            return MolekuleAuthError(code)
        return MolekuleConnectionError(f"Cognito error: {code}")
    return MolekuleConnectionError(f"Could not reach Molekule sign-in: {err!r}")


class MolekuleClient:
    """Client for api.molekule.com."""

    def __init__(self, session: ClientSession, auth: MolekuleAuth) -> None:
        """Initialize."""
        self._session = session
        self._auth = auth
        # The mobile app sends the Cognito access token; other clients are
        # known to work with the ID token. Start with the former and switch
        # if the API rejects it.
        self._use_id_token = False

    async def async_login(self) -> None:
        """Validate the credentials."""
        await self._auth.async_login()

    async def _send(
        self, method: str, url: str, json: dict[str, Any] | None, token: str | None
    ) -> tuple[int, Any]:
        """Send one request; return the status and the decoded body."""
        headers = {
            "authorization": token or "",
            "x-api-version": API_VERSION,
            "accept": "application/json",
            "content-type": "application/json",
        }
        try:
            async with self._session.request(
                method,
                url,
                json=json,
                headers=headers,
                timeout=ClientTimeout(total=API_TIMEOUT),
            ) as resp:
                if resp.status >= 400 or resp.status == 204:
                    return resp.status, None
                if not await resp.text():
                    return resp.status, None
                try:
                    return resp.status, await resp.json(content_type=None)
                except ValueError as err:
                    raise MolekuleConnectionError(
                        "Molekule API returned invalid JSON"
                    ) from err
        except (ClientError, TimeoutError) as err:
            raise MolekuleConnectionError(
                f"Error talking to the Molekule API: {err!r}"
            ) from err

    async def _request(
        self, method: str, path: str = "", json: dict[str, Any] | None = None
    ) -> Any:
        await self._auth.async_ensure_valid()
        url = f"{API_BASE_URL}/{path}" if path else API_BASE_URL
        status = 0
        # Try the token type that last worked, then the other one; if both are
        # refused, renew the tokens and go through both once more.
        for renew in (False, True):
            if renew:
                await self._auth.async_ensure_valid(force=True)
            for use_id_token in (self._use_id_token, not self._use_id_token):
                access_token, id_token = self._auth.tokens
                status, payload = await self._send(
                    method, url, json, id_token if use_id_token else access_token
                )
                if status in (401, 403):
                    continue
                self._use_id_token = use_id_token
                if status >= 400:
                    raise MolekuleConnectionError(
                        f"{method} {path.split('?')[0] or 'devices'} failed "
                        f"with HTTP {status}"
                    )
                return payload
        # Signing in worked, so asking the user for the password again would
        # not help: report this as an API problem rather than bad credentials.
        raise MolekuleConnectionError(
            f"Molekule API refused freshly issued tokens (HTTP {status})"
        )

    async def async_get_devices(self) -> dict[str, MolekuleDevice]:
        """Return all purifiers on the account, keyed by serial number."""
        payload = await self._request("GET")
        if not isinstance(payload, dict) or not isinstance(
            payload.get("content"), list
        ):
            raise MolekuleConnectionError("Unexpected device list response")
        devices: dict[str, MolekuleDevice] = {}
        for item in payload["content"]:
            if isinstance(item, dict) and item.get("serialNumber"):
                device = MolekuleDevice.from_api(item)
                devices[device.serial_number] = device
        return devices

    async def async_get_air_quality(self, serial_number: str) -> dict[str, float]:
        """Return the latest air quality readings for a purifier."""
        now = int(time.time() * 1000)
        payload = await self._request(
            "GET",
            f"{serial_number}/sensordata?aggregation=false"
            f"&fromDate={now - 3_600_000}&resolution=5&toDate={now}",
        )
        return parse_sensor_data(payload)

    async def async_set_power(self, serial_number: str, on: bool) -> None:
        """Turn a purifier on or off."""
        await self._request(
            "POST",
            f"{serial_number}/actions/set-power-status",
            {"status": "on" if on else "off"},
        )

    async def async_set_fan_speed(self, serial_number: str, speed: int) -> None:
        """Set a manual fan speed (this also leaves Auto Protect)."""
        await self._request(
            "POST", f"{serial_number}/actions/set-fan-speed", {"fanSpeed": speed}
        )

    async def async_enable_smart_mode(
        self, serial_number: str, silent: bool | None = None
    ) -> None:
        """Enable Auto Protect. Pass silent only for models that support it."""
        body = None if silent is None else {"silent": "1" if silent else "0"}
        await self._request("POST", f"{serial_number}/actions/enable-smart-mode", body)
