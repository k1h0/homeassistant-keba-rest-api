# KEBA REST API Integration for Home Assistant

This custom integration connects KEBA KeContact wallboxes to Home Assistant
through the KEBA REST API. It retrieves wallbox status and supports charging
controls and portal firmware updates where available.

This is an independent community project. It is not developed, endorsed, or
supported by KEBA, and the project has no affiliation with KEBA.

## Features

- Authenticate with a username and password using JWT login and token refresh.
- Retrieve the wallbox list and detailed wallbox data.
- Start and stop charging when permitted by the wallbox.
- Group API version, package version, API serial number, changelog, and the
  system-wide firmware update under a **KEBA System** device.
- Show each wallbox's firmware version on its own device.
- Install portal firmware updates where available, including progress and
  limited diagnostics from KEBA update logs.
- Configure the integration through Home Assistant, including reauthentication
  when credentials expire.

## Requirements and supported devices

- Home Assistant 2026.12.3 or newer.
- A KEBA wallbox reachable by Home Assistant, by default at
  `https://<wallbox-host-or-ip>:8443`.
- The wallbox address, username, and password for setup.

The integration supports KEBA wallboxes that expose the required REST API.
Firmware update availability depends on KEBA portal support and the update
description containing a recognizable version number.

## Installation

### Home Assistant Marketplace

1. Open **Settings > Marketplace**.
2. Search for **Keba Rest-API Integration**.
3. Select the integration and choose **Download** or **Install**.
4. If it is not listed, use the repository link below in the Marketplace
   interface.

[![Open repository in the Home Assistant Marketplace](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=k1h0&repository=homeassistant-keba-rest-api&category=integration)

The link opens the repository options in the Marketplace, including when the
repository is not yet in the catalog.

### Manual installation

1. Download the source code of the
   [latest release](https://github.com/k1h0/homeassistant-keba-rest-api/releases/latest)
   and extract it. The `main` branch can contain unreleased changes.
2. Copy `custom_components/integration_keba_rest_api` to
   `<config>/custom_components/integration_keba_rest_api`.
3. Restart Home Assistant.

## Setup

1. In Home Assistant, go to **Settings > Devices & services** and select
   **Add integration**.
2. Search for **Keba Rest-API Integration**.
3. Enter the connection details:
   - **Address or IP:** The hostname or IP address of the wallbox, for example
     `192.168.1.50`. You can find it in your router. You can add the protocol
     and port, for example `https://192.168.1.50:8443`.
   - **Username:** The username you use to sign in to the wallbox.
   - **Password:** The password you use to sign in to the wallbox.
4. Only if your wallbox does not use the defaults, open **Expert settings**:
   - **Default protocol:** `https` (default) or `http`. Used if the address
     does not contain a protocol.
   - **Default port:** `8443` by default. Used if the address does not contain
     a port, also for `http`.
5. Complete setup.

A protocol or port in the address always takes priority over the expert
settings.

For reference, the wallbox API documentation is available at
`https://<wallbox-host-or-ip>:8443/docs`.

If the wallbox uses a self-signed certificate, the client retries once without
SSL verification after a certificate error.

## Entities and actions

The integration creates one **KEBA System** device per config entry. It groups
the REST API version, package version, API device serial number, REST API
changelog, and system-wide firmware update entity. Each discovered wallbox is
represented by its own device, including its individual firmware version.

The **KEBA System** device also shows the station-wide **PV charging status**
(for example *Optimizing* or *Boost active*), the **PV time left** of the
current PV phase or boost, and a **Stop boost** button. *Inactive* means that
PV charging is disabled or that no PV session is running.

It also has a **Max charging current** number (6 A up to the largest maximum
current of the wallboxes) that limits the whole charging station, all day on
every day, and a **Clear current limit** button that removes this limit again.
Without a limit, the number shows *unknown*. The station may still offer less
current, for example because of its load management; the **Offered current**
sensor shows what each wallbox actually gets.

The **Price per kWh** sensor shows the price configured on the charging
station, in the currency configured in Home Assistant. Without a configured price the
station reports 0, so the sensor shows 0.

Diagnostic entities on the **KEBA System** device show the OCPP backend:
**OCPP backend configured**, **OCPP backend connected**, **OCPP status**
(*Online*, *Offline*, *Connecting* or *Stopped*), **Last OCPP heartbeat**,
**OCPP version**, and **OCPP backend address**. **OCPP charge point ID** and
**OCPP security profile** are disabled by default. Secrets of the OCPP
configuration, such as the authorization key or the default token, are never
read into Home Assistant.

An external load management via OCPP always takes priority. The integration
does not change or clear the limit, and reports why, if

- an OCPP backend is configured for the station, or its status cannot be read,
- the limit was set by an OCPP backend, or
- the limit has a time schedule, for example from the KEBA app. The number then
  only shows the limit that applies right now.

Each wallbox device provides:

- Sensors for charging state, maximum and offered current, phases, energy meter
  value, active power, and temperature.
- An **Error code** sensor. It shows the active KEBA error code, or
  **No error** when the wallbox reports none.
- **Current L1–L3** sensors with the current per phase. A single-phase wallbox
  only gets L1.
- **Voltage L1–L3** and **Power factor** sensors. These are disabled by
  default; enable them in the entity settings if you need them.
- Sensors for the current or most recent charging session: **Session energy**,
  **Session duration**, **Session start**, **Session end**, **Session status**,
  **Session end reason**, **Session token** (the RFID token that authorized
  it), and **Session cost**. While a session is running, end and end reason
  are empty and the cost is an estimate. The cost uses the currency configured
  in Home Assistant, because the wallbox only reports a number.
- An **Unlock cable** button that releases the charging cable.
- An **Available** switch. Turning it off puts the wallbox out of order, so it
  does not charge, until it is turned on again. Like the current limit, it
  cannot be switched while an OCPP backend is configured or the OCPP status is
  unknown.
- Binary sensors for **Vehicle plugged in**, **Charging session active**, and
  **Reserved**, plus the diagnostic binary sensors **Authorization required**
  and **Cable permanently locked**.

It also provides these Home Assistant actions:

| Action | Description | Required target |
| --- | --- | --- |
| `integration_keba_rest_api.fetch_data` | Immediately refreshes data for the selected wallbox. | The KEBA wallbox device |
| `integration_keba_rest_api.start_charging` | Requests that the selected wallbox starts charging, then refreshes its data. The optional `token_id` authorizes the session with that RFID token. | The KEBA wallbox device |
| `integration_keba_rest_api.stop_charging` | Requests that the selected wallbox stops charging, then refreshes its data. | The KEBA wallbox device |
| `integration_keba_rest_api.set_phases` | Switches the selected wallbox to charge with `phases` 1 or 3, then refreshes its data. Fails with a clear error if the wallbox cannot switch phases. | The KEBA wallbox device |
| `integration_keba_rest_api.start_boost` | Charges at full power for the given `duration`, bypassing PV optimization, then refreshes the data. Applies to the whole charging station. | The KEBA System device or any wallbox device |
| `integration_keba_rest_api.stop_boost` | Cancels a running boost, then refreshes the data. Applies to the whole charging station. | The KEBA System device or any wallbox device |

Select a device from this integration as the target of each action. You do not
need to enter a serial number manually.

## Configuration options

Open **Settings > Devices & services > Keba Rest-API Integration > Configure**
to change the integration options.

### Charging action confirmation timeout

Sets how long, in seconds, the integration waits for confirmation of a charging
action. The value can be set from 5 to 600 seconds; the default is 60 seconds.

## Known limitations

- Local `.keb` firmware uploads are not supported.
- The integration does not automatically remove firmware update locks. While
  the wallbox holds the update lock, the firmware update entity shows an update
  in progress, also one started outside Home Assistant, and refuses to start
  another one.
- A firmware update is offered only when the KEBA portal provides a
  recognizable version number. The portal description is shown as release
  notes.
- Charging controls are available only when allowed by the wallbox.

## Troubleshooting

- **Cannot connect:** The error message shows the address that was used. Check
  its protocol and port, and that Home Assistant can reach the wallbox there.
- **Authentication fails:** Check the address, username, and password. If
  credentials have expired, use the integration's reauthentication flow.
- **Certificate error:** For a self-signed certificate, the client retries
  once without SSL verification. Check the Home Assistant logs if the
  connection still fails.
- **Firmware update is not shown:** Check that portal firmware updates are
  supported and that the update description includes a recognizable version
  number.

If the issue persists, check the Home Assistant logs and open an issue in this
repository with relevant details. Do not include passwords, tokens, or other
credentials.

## Removing the integration

1. Remove the integration entry from **Settings > Devices & services**.
2. Remove the integration files:
   - For a Marketplace installation, open the integration in the Marketplace
     and select **Remove**.
   - For a manual installation, delete
     `custom_components/integration_keba_rest_api` from your Home Assistant
     configuration directory.
3. Restart Home Assistant.

Removing the integration entry deletes the connection details stored in Home
Assistant. No additional cleanup on the wallbox or with KEBA is required. If
you added this custom repository to the Marketplace only for this integration,
you can remove the repository there as well.
