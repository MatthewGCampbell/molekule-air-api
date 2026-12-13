"""Unit tests for the API client's parsing."""

from __future__ import annotations

import inspect
from unittest.mock import MagicMock, patch

import pytest

from custom_components.molekule.api import (
    MolekuleAuth,
    MolekuleAuthError,
    MolekuleConnectionError,
    MolekuleDevice,
    _as_bool,
    _as_int,
    parse_sensor_data,
)
from custom_components.molekule.const import DEFAULT_CAPABILITIES

from .conftest import REAL_AUTHENTICATE, REAL_RENEW, CognitoError


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("true", True),
        ("True", True),
        ("1", True),
        (1, True),
        (True, True),
        ("false", False),
        ("0", False),
        (0, False),
        ("", False),
        (None, False),
    ],
)
def test_as_bool(value, expected) -> None:
    assert _as_bool(value) is expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [("3", 3), (3, 3), ("87.0", 87), (None, None), ("", None), ("n/a", None)],
)
def test_as_int(value, expected) -> None:
    assert _as_int(value) == expected


def test_minimal_device() -> None:
    """Only a serial number is required; an unknown model gets safe defaults."""
    device = MolekuleDevice.from_api({"serialNumber": 123})
    assert device.serial_number == "123"
    assert device.name == "123"
    assert device.capabilities is DEFAULT_CAPABILITIES
    assert device.online is True
    assert device.is_on is False
    assert device.fan_speed is None
    assert device.filter_life is None
    assert device.aqi is None


def test_model_from_sub_product() -> None:
    """The model falls back to subProduct.name when model is missing."""
    device = MolekuleDevice.from_api(
        {"serialNumber": "A", "subProduct": {"name": "Air Mini Pro"}, "mode": "SMART"}
    )
    assert device.model == "Air Mini Pro"
    assert device.capabilities.max_fan_speed == 5
    assert device.is_smart


@pytest.mark.parametrize(
    "payload",
    [None, [], "x", {}, {"sensorData": None}, {"message": "Sensor data not found"}],
)
def test_parse_sensor_data_empty(payload) -> None:
    assert parse_sensor_data(payload) == {}


def test_parse_sensor_data() -> None:
    assert parse_sensor_data(
        {
            "sensorData": [
                {"type": "PM2_5", "sensorDataValue": [{"v": 1}, {"v": 2}, {"v": -1}]},
                {"type": "CO2", "sensorDataValue": [{"v": -1}, {"v": None}]},
                {"type": "RH", "sensorDataValue": [{"v": 0}]},
                {"type": "TVOC", "sensorDataValue": []},
                "junk",
            ]
        }
    ) == {"PM2_5": 2, "RH": 0}


async def _inline(func, *args):
    return func(*args)


def test_cognito_calls() -> None:
    """The real sign-in talks to Molekule's Cognito pool via pycognito."""
    auth = MolekuleAuth("me@example.com", "pw", _inline)
    with patch("pycognito.Cognito") as cognito_cls:
        REAL_AUTHENTICATE(auth)
    cognito_cls.assert_called_once_with(
        "us-west-2_KqrEZKC6r", "1ec4fa3oriciupg94ugoi84kkk", username="me@example.com"
    )
    cognito = cognito_cls.return_value
    cognito.authenticate.assert_called_once_with(password="pw")
    assert auth.tokens == (cognito.access_token, cognito.id_token)

    REAL_RENEW(auth)
    cognito.renew_access_token.assert_called_once_with()


def test_pycognito_accepts_our_arguments() -> None:
    """The installed pycognito has the interface we call."""
    from pycognito import Cognito

    inspect.signature(Cognito).bind(
        "us-west-2_KqrEZKC6r", "1ec4fa3oriciupg94ugoi84kkk", username="me@example.com"
    )
    inspect.signature(Cognito.authenticate).bind(None, password="pw")
    inspect.signature(Cognito.renew_access_token).bind(None)


def test_tokens_before_login() -> None:
    assert MolekuleAuth("a", "b", _inline).tokens == (None, None)


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (CognitoError("NotAuthorizedException"), MolekuleAuthError),
        (CognitoError("UserNotFoundException"), MolekuleAuthError),
        (CognitoError("PasswordResetRequiredException"), MolekuleAuthError),
        (CognitoError("InternalErrorException"), MolekuleConnectionError),
        (TimeoutError(), MolekuleConnectionError),
    ],
)
async def test_login_error_mapping(error, expected) -> None:
    """Only genuine credential problems count as authentication errors."""
    auth = MolekuleAuth("a", "b", _inline)
    with (
        patch.object(MolekuleAuth, "_authenticate", MagicMock(side_effect=error)),
        pytest.raises(expected),
    ):
        await auth.async_login()
