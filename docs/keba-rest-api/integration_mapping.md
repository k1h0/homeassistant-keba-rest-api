# Home Assistant integration mapping

This file is intentionally maintained separately from the generated OpenAPI
artifacts. It documents decisions made by this repository, not by the KEBA
API contract.

## Live contract

- Source: `KEBA_OPENAPI_URL` in `./docs/keba-rest-api/.env`
- Local source snapshot: `./docs/keba-rest-api/openapi_orig.json`
- Refresh command: `python3 docs/keba-rest-api/sync_openapi.py`
- Offline refresh: `python3 docs/keba-rest-api/sync_openapi.py --offline`
- The API uses OpenAPI 3.0.3 and currently reports version 2.5.0.
- The wallbox commonly exposes HTTPS on port 8443 and may use a self-signed certificate.

## Client conventions

The Home Assistant API client is in
`custom_components/integration_keba_rest_api/api.py`.

- Authenticated requests use `Authorization: Bearer <accessToken>`.
- `POST /v2/jwt/login` receives `username` and `password` and returns `accessToken` and `refreshToken`.
- `POST /v2/jwt/refresh` uses the refresh token as its Bearer token and returns a new `accessToken`.
- A 401 or 403 is treated as an authentication failure by the client wrapper.
- New methods should use the existing `_api_wrapper` instead of duplicating HTTP, timeout, SSL fallback, or token handling.
- Path parameters must be serialized safely. Do not concatenate untrusted values into URLs.
- Some API operations return CSV, binary data, or a 204 response instead of JSON. Do not assume every successful response supports `response.json()`.

## Existing wallbox data flow

`custom_components/integration_keba_rest_api/coordinator.py` performs the
regular update.

| API operation | Expected payload | Consumer |
| --- | --- | --- |
| `GET /v2/wallboxes` | Object with a `wallboxes` array | Coordinator discovers serial numbers |
| `GET /v2/wallboxes/{serialNumber}` | Wallbox object | Coordinator stores detail data by serial number |
| `POST /v2/wallboxes/{serialNumber}/start-charging` | Usually a wallbox/action response | Start service and button |
| `POST /v2/wallboxes/{serialNumber}/stop-charging` | Usually a wallbox/action response | Stop service and button |

The coordinator skips a wallbox when its detail request fails, then continues
with other discovered wallboxes. Preserve this behavior unless a new feature
explicitly requires a different failure policy.

## System information entities

The hourly update coordinator also retrieves system/API-level information:

| API operation | Expected payload | Consumer |
| --- | --- | --- |
| `GET /version` | API version string | REST API version sensor |
| `GET /package-version` | KEBA package version string | Package version sensor and update entity |
| `GET /serialnumber` | API device serial number as text or integer | System serial number sensor and device metadata |
| `GET /version/changelog` | Markdown text | Changelog sensor state uses the newest release heading; the full text is an entity attribute |

These endpoints do not identify a wallbox by serial number. They are grouped
on the `KEBA System` device for the config entry. Optional information endpoint
failures are logged without making wallbox sensors or the update entity
unavailable.

## Firmware update entity

The hourly update coordinator also drives the system-wide firmware update:

| API operation | Expected payload | Consumer |
| --- | --- | --- |
| `GET /v2/updates/portal` | `V2UpdateResponse` (200), `CheckDate` (202 = no update) | Latest version, release notes, install location |
| `POST /v2/updates/portal/check` | `V2UpdateRequest` (200) or empty (204) | Fresh portal check at setup and on `update_entity` |
| `GET /v2/updates/lock` | 200 while an update runs, 404 otherwise | `in_progress`, also for updates started outside Home Assistant; install is refused while held |
| `GET /v2/updates/request/status` | `V2StatusResponse` | Status and download percentage; read by the coordinator only while the lock is held |
| `POST /v2/updates/request` | `V2ResponseMessage` | Install action; `acceptStatus` other than `ACCEPTED` fails |
| `GET /v2/updates/log` | `V2ResponseMessage` with log lines | Redacted diagnostics after an install ends |

While the lock is held, the update coordinator refreshes every minute instead
of every hour. Without a lock the request status is not read, because it keeps
reporting the previous update's result until a new one starts.

## Wallbox fields used by entities

The wallbox detail object is the primary source for entities.

| JSON field | Usage | Notes |
| --- | --- | --- |
| `serialNumber` | Device identity | Required for coordinator and service targeting |
| `alias`, `model`, `macAddress`, `ipAddress`, `errorCode` | Entity attributes | Optional in API responses |
| `firmwareVersion` | Per-wallbox firmware sensor, entity attributes, and `DeviceInfo.sw_version` | Optional in API responses; remains distinct from the system package version |
| `state` | Main charging state sensor | Enum is defined by the `v2Wbstate` schema |
| `vehiclePlugged` | Binary sensor | Missing values are treated as false by the current entity |
| `sessionActive` | Binary sensor | Missing values are treated as false by the current entity |
| `maxPhases`, `phasesUsed` or `phaseUsed` | Phase sensors | The integration supports the observed field variants |
| `maxCurrent` | Maximum-current sensor | API value is scaled by `0.001` by the current sensor implementation |
| `meter.meterValue` | Energy sensor | API unit is mWh; current implementation scales by `0.001` |
| `meter.totalActivePower` | Power sensor | API unit is mW; current implementation scales by `0.001` |
| `meter.currentOffered` | Current sensor | API unit is mA; current implementation scales by `0.001` |
| `meter.temperature` | Temperature sensor | API unit is hundredths of a degree Celsius; current implementation scales by `0.01` |
| `errorCode` | Error code enum sensor (also an entity attribute) | Enum is defined by `v2ErrorCode`; empty values (`null`, missing, `0`, `""`) map to `no_error`, unknown values to an unknown state |
| `meter.lines[i].current` | Per-phase current sensors L1–L3 | API unit is mA; scaled by `0.001`. Lines are positional (index 0 = L1); only `meter.phasesSupported` lines (1 or 3, default 3) get sensors |
| `meter.lines[i].voltage` | Per-phase voltage sensors L1–L3 (disabled by default) | API unit is V; not scaled |
| `meter.totalPowerFactor` | Power factor sensor (disabled by default) | API unit is cos phi × 10³; scaled by `0.1` to percent |
| `authorizationEnabled` | Diagnostic binary sensor | Missing values are treated as false |
| `permanentlyLocked` | Diagnostic binary sensor | No `lock` device class, because Home Assistant reads `on` as unlocked |
| `reserved` | Binary sensor | Missing values are treated as false |
| `lastSession` (from `GET /v2/sessions`, see below) | Session sensors | Added by the coordinator to each wallbox detail; `None` if the wallbox has no session; kept from the previous poll if the session query fails |
| `lastSession.energyConsumed` | Session energy sensor | API unit is mWh; scaled by `0.001` to Wh. Falls back to `energyConsumedInKwh` × 1000, which the wallbox rounds to whole kWh |
| `lastSession.duration` | Session duration sensor | API unit is ms; scaled by `0.001` to s |
| `lastSession.startDate`, `lastSession.endDate` | Session start and end timestamp sensors | Timestamps in ms since epoch (UTC); `endDate` is empty while the session runs |
| `lastSession.status` | Session status enum sensor | Enum is defined by `v2SessionStatus` |
| `lastSession.terminationReason` | Session end reason enum sensor | Enum is defined by `v2TerminationReason`; empty while the session runs |
| `lastSession.tokenId` | Session token sensor | RFID token that authorized the session |
| `lastSession.totalPrice` | Session cost sensor | No currency in the API; the Home Assistant currency is used. Estimated while the session runs; missing when no price per kWh is configured |

| `coordinator.pv_status.pvStatus` (from `GET /v2/configs/lmgmt/pvstatus`) | PV charging status enum sensor on the KEBA System device | Enum `PVStatus` without the `PV_` prefix; kept outside `data`, `None` if the query fails |
| `coordinator.pv_status.timeLeftSec` | PV time left duration sensor on the KEBA System device | API unit is s |
| `coordinator.max_current_profile.items[].maxCurrentOffered` (from `GET /v2/profiles/chargepointmaxprofilezero`) | Max charging current number on the KEBA System device | API unit is mA; shows the item valid now (weekday and `startTime`–`stopTime` in Home Assistant's time zone); `None` on `404`, which the client treats as "no profile" instead of an error |
| `coordinator.ocpp_host_status.status` (from `GET /v2/configs/ocpp/status`) | OCPP status enum sensor, OCPP backend configured and connected binary sensors on the KEBA System device | `ONLINE`/`OFFLINE`/`PENDING` mean a backend is configured; only `STOPPED` allows current limit writes |
| `coordinator.ocpp_host_status.lastHearbeat` | Last OCPP heartbeat timestamp sensor | API unit is ms (field name is misspelled in the API); `0` means none |
| `coordinator.price_per_kwh` (from `GET /v2/configs/system/price`) | Price per kWh sensor on the KEBA System device | Plain number without currency (also accepted as text); unit is `<HA currency>/kWh`; the station reports `0` when no price is configured (live check); `None` on errors such as `400` |
| `wallboxes[].state` `UNAVAILABLE` | Available switch per wallbox (off) | Any other state means available |
| `coordinator.ocpp_config` (from `GET /v2/configs/ocpp`) | OCPP version, backend address (`address:port`), charge point ID and security profile sensors | Only these keys are kept by the client; secrets such as `ocpp_central_system_authorization_key` and `ocpp_default_token_id` are dropped |

The latest session is queried once per wallbox and poll with
`GET /v2/sessions?offset=0&limit=1&orderField=SESSION_START_DATE&orderDir=DESC&filters=SOCKET_SERIAL_NUMBER=<serialNumber>`.

Confirm units in the generated OpenAPI schemas before adding a new sensor.
Do not infer a unit from a field name alone.

## Services and actions

`custom_components/integration_keba_rest_api/services.py` resolves a Home
Assistant device target to an integration entry and wallbox serial number.

- `integration_keba_rest_api.start_charging` calls the v2 start operation. An
  optional `token_id` is sent URL-encoded as query parameter `id`.
- `integration_keba_rest_api.stop_charging` calls the v2 stop operation.
- `integration_keba_rest_api.fetch_data` requests a coordinator refresh.
- `integration_keba_rest_api.set_phases` calls
  `POST /v2/wallboxes/{serialNumber}/phase-toggle?numberOfPhases=1|3` with an
  empty JSON body. The contract documents no success body, so any 2xx response
  is accepted. HTTP 405 means the wallbox cannot switch phases and is reported
  as such. It is an action, not a select, because the API does not report the
  number of phases in use (`phaseUsed` is the phase rotation).
- The **Unlock cable** button calls `POST /v2/wallboxes/{serialNumber}/unlock`.
- The `*-sync` start/stop variants are not used: they block for up to 60 s.
- The **Max charging current** number calls
  `POST /v2/profiles/chargepointmaxprofilezero` with one item
  `00:00:00`–`24:00:00` on all seven days and `maxCurrentOffered` in mA, without
  `numberOfPhases`. The **Clear current limit** button calls
  `DELETE /v2/profiles/{name}` with the profile's name, and sends nothing if
  there is no profile.
- The **Available** switch calls
  `POST /v2/wallboxes/{serialNumber}/change-availability` with
  `{"available": true|false}` as a boolean (the API example sends a string).
- OCPP always takes priority. The **Available** switch is refused without a
  request when the OCPP status is not `STOPPED` or unknown
  (`ocpp_block_reason`). Both write paths are refused without a request
  when the OCPP status is not `STOPPED` or unknown, when the profile has an
  `ocppId`, or when it is not exactly one all-day, all-week item. The profile has
  stack level 0, so OCPP profiles with a higher stack level and
  `CHARGE_POINT_EXTERNAL_CONSTRAINTS` still limit further.
- `integration_keba_rest_api.start_boost` calls `POST /v2/configs/lmgmt/boost`
  with `{"duration": <seconds>}`; `integration_keba_rest_api.stop_boost` and the
  **Stop boost** button call `DELETE /v2/configs/lmgmt/boost`. Both are
  station-wide, so any device of the entry (including the KEBA System device)
  is a valid target.
- For boost, start, stop, phase toggle and unlock, a `V2ResponseMessage` whose
  `acceptStatus` is not `ACCEPTED` is raised as an error even with HTTP 200.
- Start and stop handlers refresh the coordinator after the command completes.
- New actions should follow the same device-target resolution and refresh pattern.

## Prioritized endpoint groups

When implementing additional endpoints, inspect the generated
`endpoint_index.md` first, then the exact operation in `openapi_pretty.json`.

1. Authentication: `/v2/jwt/login`, `/v2/jwt/refresh`, and fresh-login behavior.
2. Wallbox state: list, detail, state, dipswitch, and change-availability operations.
3. Charging actions: normal and synchronous start/stop, phase toggle, and session stop.
4. Sessions: list, detail, filters, statistics, and exports.
5. Meter/MVA: synchronization status, synchronization, and CSV exports.
6. Configuration: only add a configuration endpoint when it has a clear Home Assistant entity or service use case.

## Implementation checklist

- Confirm the exact v2 path, HTTP method, parameters, request content type, and response statuses in `openapi_pretty.json`.
- Resolve every response `$ref` before choosing a return type.
- Decide whether the response is JSON, empty, CSV, or binary.
- Add one focused client method using `_api_wrapper`.
- Add the smallest corresponding Home Assistant entity, button, or service surface.
- Preserve token refresh and SSL fallback behavior.
- Use a safe path-parameter builder or URL quoting for serial numbers and other identifiers.
- Add mocked HTTP coverage for success, authentication failure, malformed/optional payloads, and non-JSON responses where applicable.