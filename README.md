# Molekule for Home Assistant

A Home Assistant custom integration for Molekule air purifiers. It signs in to
the Molekule cloud with the same account you use in the Molekule app and adds
every purifier on that account.

This project is not affiliated with or endorsed by Molekule. It uses the
private API of the Molekule mobile app, which can change without notice.

## What you get

For each purifier:

| Entity | Notes |
| --- | --- |
| Fan | On/off and fan speed. Auto Protect is offered as a preset on models that have it (`auto`, plus `silent` on the Air Pro). |
| Filter life sensor | Remaining PECO filter life in percent. |
| Connectivity sensor | Whether the purifier is connected to the Molekule cloud. |
| Air quality sensor | Good / Moderate / Bad / Very bad. Air Pro and Air Mini+ only. |
| PM2.5 sensor | Air Pro and Air Mini+ only. |
| PM10, VOC, CO2 and humidity sensors | Air Pro only. |

Supported models and their fan speeds:

| Model | Speeds | Auto Protect | Air quality sensors |
| --- | --- | --- | --- |
| Air | 3 | no | no |
| Air Mini | 5 | no | no |
| Air Mini+ | 5 | yes | PM2.5 |
| Air Pro | 6 | yes, standard and silent | PM2.5, PM10, VOC, CO2, humidity |

A model that is not in this list is added with six speeds and no Auto Protect
or air quality sensors. Please open an issue with the diagnostics download so
it can be added properly.

## Installation

### HACS / Home Assistant Marketplace

1. Add `https://github.com/MatthewGCampbell/molekule-air-api` as a custom
   repository of type **Integration**.
2. Install **Molekule** and restart Home Assistant.

### Manual

1. Copy the `custom_components/molekule` folder from this repository into the
   `custom_components` folder of your Home Assistant configuration directory
   (create `custom_components` if it does not exist).
2. Restart Home Assistant.

## Setup

1. Go to **Settings → Devices & services → Add integration** and pick
   **Molekule**.
2. Enter the email and password of your Molekule account.

The update interval (60 seconds by default) can be changed with the
**Configure** button on the integration. If you change your Molekule password,
Home Assistant asks you for the new one.

## Notes and limitations

- Everything goes through the Molekule cloud; there is no local control. A
  command shows in Home Assistant right away and is confirmed against the
  cloud a few seconds later.
- A purifier that the cloud reports as offline shows its fan and air quality
  entities as unavailable. Filter life and connectivity stay available.
- The VOC sensor assumes the cloud reports parts per billion.
- The integration was developed against a simulated Molekule cloud built from
  the API calls in this repository and other open-source Molekule clients. If
  something does not match your purifier, open an issue and attach the
  diagnostics download (**Settings → Devices & services → Molekule → ⋮ →
  Download diagnostics**); serial numbers and account details are removed
  from it.

## Development

```bash
pip install -r requirements_test.txt
```

```bash
pytest
```

The tests run the integration inside a real Home Assistant core with the
Molekule HTTP API and the Cognito sign-in replaced by fakes.

## API exploration scripts

The scripts this integration grew out of are kept in [`examples/`](examples):
a small command line client and a token lifetime test. They need
`pycognito` and `requests`.
