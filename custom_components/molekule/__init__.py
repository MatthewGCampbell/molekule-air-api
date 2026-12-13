"""The Molekule air purifier integration."""

from __future__ import annotations

from homeassistant.const import CONF_PASSWORD, CONF_USERNAME, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.device_registry import DeviceEntry

from .api import MolekuleAuth, MolekuleClient
from .const import DOMAIN
from .coordinator import MolekuleConfigEntry, MolekuleCoordinator

PLATFORMS: list[Platform] = [Platform.BINARY_SENSOR, Platform.FAN, Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: MolekuleConfigEntry) -> bool:
    """Set up Molekule from a config entry."""
    auth = MolekuleAuth(
        entry.data[CONF_USERNAME],
        entry.data[CONF_PASSWORD],
        hass.async_add_executor_job,
    )
    client = MolekuleClient(async_get_clientsession(hass), auth)
    coordinator = MolekuleCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()

    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: MolekuleConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def _async_update_listener(
    hass: HomeAssistant, entry: MolekuleConfigEntry
) -> None:
    """Reload when the options change."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: MolekuleConfigEntry, device: DeviceEntry
) -> bool:
    """Allow removing a device that is no longer on the account."""
    return not any(
        identifier[0] == DOMAIN and identifier[1] in entry.runtime_data.data
        for identifier in device.identifiers
    )
