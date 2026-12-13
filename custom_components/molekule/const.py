"""Constants for the Molekule integration."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

DOMAIN: Final = "molekule"
MANUFACTURER: Final = "Molekule"

# AWS Cognito application the Molekule mobile app signs in with.
COGNITO_USER_POOL_ID: Final = "us-west-2_KqrEZKC6r"
COGNITO_CLIENT_ID: Final = "1ec4fa3oriciupg94ugoi84kkk"

API_BASE_URL: Final = "https://api.molekule.com/users/me/devices"
API_VERSION: Final = "1.0"
API_TIMEOUT: Final = 20

# Cognito tokens last one hour; renew a little early.
TOKEN_LIFETIME: Final = 50 * 60

CONF_SCAN_INTERVAL: Final = "scan_interval"
DEFAULT_SCAN_INTERVAL: Final = 60
MIN_SCAN_INTERVAL: Final = 30
MAX_SCAN_INTERVAL: Final = 3600

MODE_OFF: Final = "off"
MODE_SMART: Final = "smart"

PRESET_AUTO: Final = "auto"
PRESET_SILENT: Final = "silent"

AQI_LEVELS: Final = ["good", "moderate", "bad", "very bad"]

# AutoFunctionality values
AUTO_NONE: Final = 0
AUTO_BASIC: Final = 1  # Auto Protect on/off
AUTO_SILENT: Final = 2  # Auto Protect with standard/silent variants

# AirQualityMonitor values
AQ_NONE: Final = 0
AQ_FULL: Final = 1  # PM2.5, PM10, VOC, CO2, humidity
AQ_PM25: Final = 2  # PM2.5 only


@dataclass(frozen=True, slots=True)
class Capabilities:
    """What a purifier model can do."""

    max_fan_speed: int
    auto: int
    air_quality: int


# Keyed by the "model" field the Molekule API reports.
MODEL_CAPABILITIES: Final[dict[str, Capabilities]] = {
    "Molekule Air": Capabilities(3, AUTO_NONE, AQ_NONE),
    "Air Mini Basic": Capabilities(5, AUTO_NONE, AQ_NONE),
    "Air Mini Pro": Capabilities(5, AUTO_BASIC, AQ_PM25),
    "Sequoia Basic": Capabilities(6, AUTO_SILENT, AQ_FULL),
}
DEFAULT_CAPABILITIES: Final = Capabilities(6, AUTO_NONE, AQ_NONE)

# Marketing names for the API model identifiers.
MODEL_NAMES: Final[dict[str, str]] = {
    "Molekule Air": "Air",
    "Air Mini Basic": "Air Mini",
    "Air Mini Pro": "Air Mini+",
    "Sequoia Basic": "Air Pro",
}
