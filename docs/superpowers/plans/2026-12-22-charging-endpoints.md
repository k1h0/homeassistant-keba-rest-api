# Ladebezogene API-Erweiterungen – Implementierungsplan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Die Integration bekommt mehr Funktionen fürs Laden von Fahrzeugen: Status, Ladevorgänge, PV/Boost und Ladesteuerung. Konfiguration und Administration der Wallbox bleiben außen vor.

**Architecture:** Jeder Schritt liegt in einem eigenen Git-Branch und wird einzeln gemergt. Neue Endpunkte kommen in den bestehenden Client `api.py` und laufen über `_api_wrapper`. Neue Daten hängen am bestehenden Coordinator: am `wallboxes`-Envelope und an den Details pro Wallbox. Aktionen verwenden das vorhandene Device-Targeting und lösen danach einen Coordinator-Refresh aus.

**Tech Stack:** Home Assistant 2026.12.2, aiohttp, pytest-homeassistant-custom-component, ruff, mypy.

**Spec:** Die Endpunkt-Empfehlung aus der Sitzung vom 2026-12-22. Verbindlich ist der Vertrag in `docs/keba-rest-api/openapi_pretty.json` (API 2.5.0).

## Global Constraints

- Ziel ist Quality-Scale-Tier Silver. Vor jeder Änderung die betroffenen Regeln in `docs/quality-scale/<rule-id>.md` lesen.
- Jedes Modul braucht mehr als 95 % Coverage. Tests werden weder abgeschwächt noch übersprungen.
- Pro Schritt müssen grün sein: `ruff check .`, `mypy custom_components` und `pytest --cov=custom_components/integration_keba_rest_api --cov-report=term-missing`.
- Einheiten und Skalierung kommen aus dem OpenAPI-Schema, nicht aus dem Feldnamen.
- Neue Entitäten bekommen einen `translation_key`. Die Namen stehen in `strings.json`, `translations/en.json` und `translations/de.json`.
- Antworten können Nicht-JSON, CSV, Binärdaten oder 204 sein. Das muss explizit behandelt werden.
- Pfadparameter wie die Seriennummer werden URL-sicher serialisiert.
- `.env`, Credentials, Tokens und Live-Payloads werden nicht committet.

## Branch-Strategie

| Schritt | Branch | Inhalt |
|---|---|---|
| 0 | `feat/step-0-wallbox-payload-sensors` | Ungenutzte Felder aus `GET /v2/wallboxes/{serialNumber}` |
| 1 | `feat/step-1-charging-session-sensors` | Aktueller bzw. letzter Ladevorgang über `GET /v2/sessions` |
| 2 | `feat/step-2-pv-status-boost` | `GET /v2/configs/lmgmt/pvstatus`, `POST`/`DELETE /v2/configs/lmgmt/boost` |
| 3 | `feat/step-3-charging-controls` | Phasenumschaltung, Start mit RFID-Token, `*-sync`-Varianten, Entriegeln |
| 4 | `feat/step-4-current-limit-profile` | Ladestrombegrenzung über `/v2/profiles/chargepointmaxprofilezero` |
| 5 | `feat/step-5-price-availability` | Optional: Strompreis, Verfügbarkeit |

Jeder Branch zweigt vom aktuellen `main` ab, nachdem der vorige Schritt gemergt ist. Ist er noch nicht gemergt, zweigt der neue Branch vom vorigen Branch ab, und das wird im PR vermerkt. Die Schritte 1 bis 5 sind unten nur skizziert. Sie werden zu Beginn des jeweiligen Schritts in diesem Dokument zu Tasks im Format von Schritt 0 ausgearbeitet.

## Review Focus (Schritt 0)

1. **Kein Fehler aktiv.** Das Schema sagt nicht, wie „kein Fehler“ aussieht. Erwartet wird, dass `errorCode` als `null`, fehlendes Feld, `0` oder `""` den Zustand `no_error` ergibt und nicht `unknown`. Test: `test_error_code_sensor_no_error_values`.
2. **Unbekannter Fehlercode** aus neuerer Firmware, der nicht im Enum steht. Erwartet wird Zustand `None` (unknown) und kein Absturz durch eine ungültige ENUM-Option. Test: `test_error_code_sensor_unknown_value`.
3. **Einphasige Wallbox** (`meter.phasesSupported == 1`). Erwartet werden nur die Sensoren für L1 und keine dauerhaft unbekannten Sensoren für L2/L3. Test: `test_line_sensors_follow_phases_supported`.
4. **`meter.lines` fehlt oder ist kürzer als erwartet.** Erwartet wird Zustand `None` und kein `IndexError`. Test: `test_line_sensor_missing_lines`.
5. **Nicht-numerische Werte** in `current`, `voltage` oder `totalPowerFactor`. Erwartet wird `None`, so wie `_safe_mul` das heute schon macht. Test: `test_line_and_power_factor_invalid_values`.

---

## Schritt 0: Ungenutzte Felder aus dem Wallbox-Payload

Die Felder kommen aus Schema `v2Wallbox` und `v2MeterInfo`:

| Feld | Entität | Skalierung, Einheit | Kategorie, Default |
|---|---|---|---|
| `errorCode` (Enum `v2ErrorCode`) | Sensor `error_code`, `SensorDeviceClass.ENUM` | Optionen: Enum-Werte kleingeschrieben plus `no_error` | aktiv |
| `meter.lines[i].current` | Sensor `line_current_<n>` (n = 1..3), CURRENT | mA × 0,001 → A | aktiv |
| `meter.lines[i].voltage` | Sensor `line_voltage_<n>`, VOLTAGE | V, unverändert | deaktiviert |
| `meter.totalPowerFactor` | Sensor `power_factor`, POWER_FACTOR | ‰ × 0,1 → % | deaktiviert |
| `authorizationEnabled` | Binärsensor `authorization_enabled` | – | DIAGNOSTIC |
| `permanentlyLocked` | Binärsensor `permanently_locked` (ohne Device-Class, weil LOCK eine invertierte Bedeutung hat) | – | DIAGNOSTIC |
| `reserved` | Binärsensor `reserved` | – | aktiv |

`lines[i]` wird über die Position zugeordnet: Index 0 entspricht L1. `socketPhase` beschreibt die Verdrahtung und dient nicht als Schlüssel. Die Anzahl der Phasensensoren ist `meter.phasesSupported`, wenn der Wert 1 oder 3 ist, sonst 3. Sie wird beim Anlegen der Entitäten aus den Daten der jeweiligen Wallbox bestimmt.

Unique IDs folgen dem bestehenden Muster `wallbox_{serial}_{key}`. Die Schlüssel sind `errorCode`, `lineCurrent1`..`lineCurrent3`, `lineVoltage1`..`lineVoltage3`, `totalPowerFactor`, `authorizationEnabled`, `permanentlyLocked` und `reserved`.

### Task 0.1: Sensoren für Fehlercode, Phasenwerte und Leistungsfaktor

**Files:**
- Modify: `custom_components/integration_keba_rest_api/sensor.py`
- Modify: `custom_components/integration_keba_rest_api/strings.json`, `translations/en.json`, `translations/de.json`
- Modify: `tests/conftest.py` (Fixture `wallbox_detail` um `meter.lines`, `meter.totalPowerFactor` und `meter.phasesSupported` erweitern; `errorCode` auf `None` setzen)
- Test: `tests/components/integration_keba_rest_api/test_platforms.py`

**Interfaces:**
- Produces: `ERROR_CODE_OPTIONS: list[str]`, `_definitions_for(wallbox: dict) -> list[SensorEntityDescription]` in `sensor.py`. Die Setup-Funktion und der Listener für neue Wallboxen verwenden beide `_definitions_for`.
- `WallboxSensor.__init__` übernimmt zusätzlich `translation_key`, `entity_category`, `entity_registry_enabled_default`, `options` und `translation_placeholders` aus der Description. Ist ein `translation_key` gesetzt, wird kein `_attr_name` gesetzt.

- [x] **Step 1: Failing Tests schreiben**
  - `test_error_code_sensor_values`: `errorCode="OVERHEAT"` ergibt `native_value == "overheat"`, Device-Class ENUM, und `"no_error"` steht in den Optionen.
  - `test_error_code_sensor_no_error_values`: `None`, fehlendes Feld, `0` und `""` ergeben jeweils `"no_error"`.
  - `test_error_code_sensor_unknown_value`: `"SOMETHING_NEW"` ergibt `None`.
  - `test_line_sensor_values`: Fixture-Lines `[{current: 15800, voltage: 231}, {15900, 229}, {16000, 230}]` ergeben `lineCurrent2 == 15.9` und `lineVoltage3 == 230`.
  - `test_line_sensor_missing_lines`: Ohne `lines` oder mit nur einer Line ergibt `lineCurrent3` den Wert `None`.
  - `test_line_and_power_factor_invalid_values`: `"bad"` ergibt `None`, und `totalPowerFactor=987` ergibt `98.7`.
  - `test_line_sensors_follow_phases_supported`: Bei `phasesSupported=1` erzeugt `_definitions_for` keine `lineCurrent2/3`- und `lineVoltage2/3`-Sensoren. Bei `3` oder fehlendem Wert werden alle angelegt.
  - `test_new_sensor_metadata`: Spannung und Leistungsfaktor haben `entity_registry_enabled_default is False`, und `translation_key`/`translation_placeholders` sind gesetzt (`{"line": "L2"}`).
  - In `test_platform_setup_and_dynamic_entities` die erwartete Sensoranzahl von 13 auf 21 anpassen (9 + 8 neue pro Wallbox + 4 System).
- [x] **Step 2: Tests laufen lassen, FAIL erwartet**
  `pytest tests/components/integration_keba_rest_api/test_platforms.py -v`
- [x] **Step 3: Implementieren.** Die Definitionen kommen in `SENSOR_DEFINITIONS`, das Mapping für `native_value` wird ergänzt. Translation-Keys: `error_code` (mit `state`-Übersetzungen für alle Optionen), `line_current` („Current {line}“ / „Strom {line}“), `line_voltage` („Voltage {line}“ / „Spannung {line}“), `power_factor`.
- [x] **Step 4: Tests laufen lassen, PASS erwartet**
- [x] **Step 5: Commit** `feat: add error code, per-phase and power factor sensors`

### Task 0.2: Binärsensoren für Autorisierung, Dauerverriegelung und Reservierung

**Files:**
- Modify: `custom_components/integration_keba_rest_api/binary_sensor.py`
- Modify: `strings.json`, `translations/en.json`, `translations/de.json`
- Modify: `tests/conftest.py` (`authorizationEnabled: True`, `permanentlyLocked: False`, `reserved: False`)
- Test: `tests/components/integration_keba_rest_api/test_platforms.py`

**Interfaces:**
- `WallboxBinarySensor.__init__` setzt `_attr_name` nur dann, wenn die Description keinen `translation_key` hat.

- [x] **Step 1: Failing Tests schreiben**
  - `test_new_binary_sensors`: `authorizationEnabled` ist an, `permanentlyLocked` und `reserved` sind aus. Die beiden ersten haben die Kategorie `EntityCategory.DIAGNOSTIC`, und `translation_key` ist gesetzt.
  - In `test_platform_setup_and_dynamic_entities` die erwartete Anzahl der Binärsensoren von 2 auf 5 anpassen.
- [x] **Step 2: Tests laufen lassen, FAIL erwartet**
- [x] **Step 3: Drei Descriptions in `BINARY_SENSOR_DEFINITIONS` ergänzen, Übersetzungen hinzufügen**
- [x] **Step 4: Vollständige Checks:** `ruff check .`, `mypy custom_components`, `pytest --cov=... --cov-report=term-missing`. Jedes Modul muss über 95 % liegen.
- [x] **Step 5:** In `quality_scale.yaml` die Evidence von `entity-device-class` und `entity-disabled-by-default` aktualisieren. Den Status nur ändern, wenn die Regel vollständig erfüllt ist.
- [x] **Step 6:** Die neuen Entitäten in der README-Entitätsliste dokumentieren und in `docs/keba-rest-api/integration_mapping.md` das Mapping ergänzen.
- [x] **Step 7: Commit** `feat: add authorization, permanent lock and reservation binary sensors`

---

## Schritt 1: Sensoren für den aktuellen bzw. letzten Ladevorgang

Ergebnis der Schema-Prüfung (`v2Session`, `GET /v2/sessions`):

| Feld | Einheit laut Schema | Entität (`translation_key`) | Skalierung |
|---|---|---|---|
| `energyConsumed` (required) | mWh (Differenz der Zählerstände, die in mWh angegeben sind) | `session_energy`, ENERGY, `TOTAL_INCREASING` | × 0,001 → Wh, angezeigt in kWh. Fehlt der Wert, wird `energyConsumedInKwh` × 1000 verwendet |
| `duration` | ms | `session_duration`, DURATION | × 0,001 → s, angezeigt in min |
| `startDate` (required) | Timestamp; die Beispiele im Schema verwenden ms | `session_start`, TIMESTAMP | ms → UTC-`datetime` |
| `endDate` | Timestamp (ms) | `session_end`, TIMESTAMP | `None`, solange der Ladevorgang läuft |
| `status` (`v2SessionStatus`) | Enum `INITIATED`, `PWM_CHARGING`, `BLOCKED`, `CLOSED` | `session_status`, ENUM | kleingeschrieben |
| `terminationReason` (`v2TerminationReason`) | Enum mit 16 Werten | `session_termination_reason`, ENUM | kleingeschrieben; `None`, solange der Ladevorgang läuft |
| `tokenId` | String | `session_token_id` | unverändert |
| `totalPrice` | Zahl, ohne Währung (bei laufendem Ladevorgang eine Schätzung) | `session_total_price`, MONETARY | Einheit ist `hass.config.currency` |

Abfrage pro Wallbox und Poll: `GET /v2/sessions?offset=0&limit=1&orderField=SESSION_START_DATE&orderDir=DESC&filters=SOCKET_SERIAL_NUMBER=<sn>`. Die Antwort ist `{"sessions": [...]}`. Ist die Liste leer, gibt es noch keinen Ladevorgang.

Benennung (Entscheidung vom 2026-12-22): Die deutschen Namen verwenden „Ladesitzung“ (z. B. „Dauer Ladesitzung“), weil `duration` die gesamte Zeit vom Beginn bis zum Ende der Session misst, einschließlich Pausen. Die reine Ladezeit ist das nicht. Die Dauer wird in Stunden angezeigt.

Unique IDs: `wallbox_{serial}_sessionEnergy`, `…_sessionDuration`, `…_sessionStart`, `…_sessionEnd`, `…_sessionStatus`, `…_sessionTerminationReason`, `…_sessionTokenId`, `…_sessionTotalPrice`.

### Review Focus (Schritt 1)

1. **Abfrage des Ladevorgangs schlägt fehl**, die Abfrage der Wallbox aber nicht. Erwartet wird: Die Wallbox-Daten bleiben verfügbar, und `lastSession` behält den Wert des vorigen Polls. Test: `test_wallbox_coordinator_session_error_keeps_previous`.
2. **Noch nie geladen** (`sessions: []`) oder eine Antwort, die kein Dict ist. Erwartet wird `lastSession = None` und für alle Session-Sensoren der Zustand `None`, ohne Absturz. Tests: `test_get_latest_session_empty_or_invalid`, `test_session_sensors_without_session`.
3. **Laufender Ladevorgang** ohne `endDate` und ohne `terminationReason`. Erwartet wird für Ende und Grund `None`, während Energie und Dauer Werte haben. Test: `test_session_sensors_ongoing`.
4. **Unbekannte Enum-Werte** aus neuerer Firmware. Erwartet wird `None`. Test: `test_session_enum_unknown_values`.
5. **Seriennummer mit Sonderzeichen** in der Query. Erwartet wird, dass sie URL-kodiert wird. Test: `test_get_latest_session_query`.

### Task 1.1: API-Methode und Abfrage im Coordinator

**Files:**
- Modify: `custom_components/integration_keba_rest_api/api.py`, `coordinator.py`
- Modify: `tests/conftest.py` (Fixture `session_detail`, `mock_api.async_get_latest_session`)
- Test: `tests/components/integration_keba_rest_api/test_api.py`, `test_coordinator.py`

**Interfaces:**
- Produces: `KebaRestIntegrationApiClient.async_get_latest_session(serial_number: str) -> dict | None`. Die Query wird mit `urllib.parse.urlencode` gebaut.
- Produces: Das Detail-Dict jeder Wallbox im Coordinator bekommt den Schlüssel `"lastSession"` (`dict | None`).

- [x] **Step 1: Failing Tests schreiben**
  - `test_get_latest_session_query`: Die URL enthält `offset=0`, `limit=1`, `orderField=SESSION_START_DATE`, `orderDir=DESC` und `filters=SOCKET_SERIAL_NUMBER%3D12+3%2F4` (bei Seriennummer `12 3/4`). Rückgabe ist der erste Eintrag.
  - `test_get_latest_session_empty_or_invalid`: `{"sessions": []}`, `{}`, `"x"` und `{"sessions": ["x"]}` ergeben `None`.
  - `test_wallbox_coordinator_success` erweitern: Das Ergebnis enthält `lastSession == session_detail`.
  - `test_wallbox_coordinator_session_error_keeps_previous`: Der erste Poll liefert eine Session, der zweite wirft `KebaRestIntegrationApiClientError`. Erwartet wird, dass `lastSession` gleich bleibt. Ohne vorige Daten ist es `None`.
- [x] **Step 2: FAIL prüfen**
- [x] **Step 3: Implementieren**
- [x] **Step 4: PASS prüfen**
- [x] **Step 5: Commit** `feat: fetch latest charging session per wallbox`

### Task 1.2: Sensoren für den Ladevorgang

**Files:**
- Modify: `custom_components/integration_keba_rest_api/sensor.py`, `strings.json`, `translations/en.json`, `translations/de.json`
- Test: `tests/components/integration_keba_rest_api/test_platforms.py`

**Interfaces:**
- Consumes: `wb["lastSession"]` aus Task 1.1.
- Produces: `SESSION_STATUS_OPTIONS`, `TERMINATION_REASON_OPTIONS: list[str]` in `sensor.py`.

- [x] **Step 1: Failing Tests schreiben**
  - `test_session_sensor_values`: Aus `energyConsumed=12345678` wird 12345.678 Wh. Aus `duration=5400000` werden 5400 s. `startDate=1766390400000` ergibt `datetime(2025, 12, 22, 8, 0, tzinfo=UTC)`. `status="CLOSED"` ergibt `"closed"`, `terminationReason="UNPLUG_EV"` ergibt `"unplug_ev"`. `tokenId` wird übernommen, `totalPrice=3.7` ergibt 3.7 mit Einheit `hass.config.currency`.
  - `test_session_energy_fallback_kwh`: Fehlt `energyConsumed`, ergibt `energyConsumedInKwh=1.5` den Wert 1500 Wh.
  - `test_session_sensors_ongoing`, `test_session_sensors_without_session`, `test_session_enum_unknown_values` wie im Review Focus beschrieben.
  - `test_platform_setup_and_dynamic_entities`: erwartete Sensoranzahl 21 → 29. `test_sensor_setup_without_system_coordinator`: 17 → 25.
- [x] **Step 2: FAIL prüfen**
- [x] **Step 3: Implementieren**, mit Übersetzungen für die Namen und die Enum-Zustände
- [x] **Step 4: Vollständige Checks** (ruff, mypy, pytest mit Coverage über 95 % pro Modul)
- [x] **Step 5:** README, `integration_mapping.md` und die Evidence in `quality_scale.yaml` aktualisieren
- [x] **Step 6: Commit** `feat: add charging session sensors`
- [x] **Step 7: Live-Prüfung** mit `./scripts/develop`, nur mitlesen. Bestätigt:
  - `endDate - startDate` ist gleich `duration`. Beide Werte sind in ms.
  - `energyConsumed` ist gleich `endingMeterValue - startingMeterValue`, also mWh.
  - `energyConsumedInKwh` ist auf ganze kWh gerundet (20.0 statt 20.7558) und taugt deshalb nur als Fallback.
  - Ohne konfigurierten Preis (`price: 0.0`) fehlt `totalPrice`, und die Kosten sind `unknown`.
  - Der Filter `SOCKET_SERIAL_NUMBER%3D<sn>` wird korrekt ausgewertet.

## Schritt 2: PV-Status und Boost

Ergebnis der Schema-Prüfung:

| Operation | Vertrag | Verwendung |
|---|---|---|
| `GET /v2/configs/lmgmt/pvstatus` | `200`: `{"pvStatus": PVStatus, "timeLeftSec": int}`; `400`/`500`: `V2ResponseMessage` | Abfrage bei jedem Poll des Wallbox-Coordinators |
| `POST /v2/configs/lmgmt/boost` | Body `{"duration": <Sekunden>}`; `200`/`400`/`500`: `V2ResponseMessage` | Aktion `start_boost` |
| `DELETE /v2/configs/lmgmt/boost` | ohne Body; `200`/`400`/`500`: `V2ResponseMessage` | Aktion `stop_boost` und Button „Boost beenden“ |

- `PVStatus` hat die Werte `PV_NONE`, `PV_PRE_CHARGING`, `PV_OPTIMIZING`, `PV_X1_ACTIVE` und `PV_BOOST`. `PV_NONE` bedeutet zweierlei: PV ist deaktiviert, oder PV ist aktiv, aber es läuft gerade nichts.
- Ein `V2ResponseMessage` mit `acceptStatus` `REJECTED`, `NOT_FOUND` oder `FAILED` gilt als Fehler, auch wenn der HTTP-Status 200 ist.
- Alle drei Operationen gelten für die ganze Ladestation, nicht für eine einzelne Wallbox. Deshalb hängen die Entitäten am Gerät **KEBA System**. Als Ziel der Aktionen kann ein beliebiges Gerät des Config-Entries gewählt werden, also das System-Gerät oder eine Wallbox.

Entitäten am System-Gerät:

| Entität (`translation_key`) | Quelle | Details |
|---|---|---|
| Sensor `pv_status`, ENUM | `pvStatus` | Optionen ohne das Präfix `PV_`, kleingeschrieben: `none`, `pre_charging`, `optimizing`, `x1_active`, `boost` |
| Sensor `pv_time_left`, DURATION | `timeLeftSec` | in s, angezeigt in min; `None`, wenn der Wert fehlt |
| Button `stop_boost` | `DELETE …/boost` | danach Refresh des Coordinators |

Aktionen:
- `start_boost`: Felder `device_id` (Pflicht) und `duration` (Pflicht, HA-Duration-Selector, größer als 0). Gesendet wird `{"duration": int(total_seconds)}`, danach folgt ein Refresh.
- `stop_boost`: Feld `device_id`, danach folgt ein Refresh.

Unique IDs: `{entry_id}_pv_status`, `{entry_id}_pv_time_left`, `{entry_id}_stop_boost_button`.

### Review Focus (Schritt 2)

1. **PV-Endpunkt nicht verfügbar** (`400`/`500`, z. B. ohne PV-Konfiguration). Erwartet wird, dass die Wallbox-Daten weiter aktualisiert werden und `pv_status` `None` ist, ohne `UpdateFailed`. Test: `test_wallbox_coordinator_pv_status_error`.
2. **Boost wird abgelehnt**: HTTP 200 mit `acceptStatus: REJECTED`. Erwartet wird ein `HomeAssistantError` mit der Meldung der API, kein stiller Erfolg. Tests: `test_boost_rejected_raises`, `test_start_boost_service_errors`.
3. **Dauer 0 oder negativ** in `start_boost`. Erwartet wird ein `ServiceValidationError`, bevor ein Request gesendet wird. Test: `test_start_boost_service_invalid_duration`.
4. **Ziel ist das System-Gerät**, das keine Seriennummer hat. Erwartet wird, dass das Ziel aufgelöst wird; für Start/Stop des Ladens gilt dagegen weiterhin, dass eine Wallbox nötig ist. Test: `test_resolve_entry_target_system_device`.
5. **Unbekannter `pvStatus`** oder ein Payload, der kein Dict ist. Erwartet wird `None`. Test: `test_pv_sensors_unknown_values`.

### Task 2.1: API-Methoden und Abfrage im Coordinator

**Files:** `api.py`, `coordinator.py`, `tests/conftest.py`, `test_api.py`, `test_coordinator.py`

**Interfaces:**
- `async_get_pv_status() -> dict | None`
- `async_start_boost(duration: int) -> Any`
- `async_stop_boost() -> Any`
- `_raise_if_not_accepted(resp: Any) -> None` wirft `KebaRestIntegrationApiClientError`, wenn `acceptStatus` nicht `ACCEPTED` ist.
- `KebaDataUpdateCoordinator.pv_status: dict | None`. Der Wert wird bei jedem Poll gesetzt und ist bei einem Fehler `None`. Er liegt außerhalb von `data`, damit `data` weiterhin von Seriennummer auf Wallbox abbildet.

- [x] Failing Tests: `test_endpoint_methods` (neue Methoden), `test_start_boost_payload`, `test_boost_rejected_raises`, `test_get_pv_status_invalid`, `test_wallbox_coordinator_pv_status`, `test_wallbox_coordinator_pv_status_error`
- [x] FAIL prüfen → implementieren → PASS prüfen
- [x] Commit `feat: fetch PV status and add boost API calls`

### Task 2.2: Entitäten und Aktionen

**Files:** `sensor.py`, `button.py`, `services.py`, `services.yaml`, `strings.json`, `translations/*.json`, `test_platforms.py`, `test_services.py`

**Interfaces:**
- `PV_STATUS_OPTIONS: list[str]` in `sensor.py`
- `KebaPvSensor(coordinator, key)` und `KebaBoostButton(coordinator)`, beide am System-Gerät (Default von `KebaRestIntegrationEntity`)
- `_resolve_entry_target(hass, call) -> KebaRestIntegrationConfigEntry` in `services.py`. `_resolve_device_target` verwendet diese Funktion intern.

- [x] Failing Tests: `test_pv_sensor_values`, `test_pv_sensors_unknown_values`, `test_stop_boost_button`, `test_resolve_entry_target_system_device`, `test_boost_services`, `test_start_boost_service_invalid_duration`, `test_start_boost_service_errors`; Anpassung der Entitätsanzahlen in `test_platform_setup_and_dynamic_entities`
- [x] FAIL prüfen → implementieren → PASS prüfen
- [x] Vollständige Checks; README (Aktionen, Entitäten), `integration_mapping.md`, Evidence in `quality_scale.yaml` (`action-setup`, `docs-actions`)
- [x] Commit `feat: add PV status sensors and boost actions`
- [x] Live-Prüfung mit `./scripts/develop`, nur mitlesen. **Boost nicht ausgelöst**, weil die Wallbox in Betrieb ist. Ergebnis:
  - `pvstatus` antwortet mit 200 und `{"pvStatus": "PV_NONE", "timeLeftSec": 0}`. Ohne laufende PV-Session meldet die Wallbox also `0` und lässt das Feld nicht weg.
  - Die Entitäten am Gerät KEBA System werden angelegt.
  - Die Aktionen `start_boost` und `stop_boost` werden registriert.
  - Offen: Ob die Wallbox einen Boost bei deaktiviertem PV mit `REJECTED` (HTTP 200) oder mit 400 ablehnt, lässt sich nur durch Auslösen prüfen. Beide Fälle werden als Fehler gemeldet.

## Schritt 3: Ladesteuerung

Ergebnis der Schema-Prüfung:

| Operation | Vertrag | Verwendung |
|---|---|---|
| `POST /v2/wallboxes/{sn}/start-charging?id=<token>` | Query `id` optional; `200`: `v2Wallbox`; `400`/`500`: `V2ResponseMessage` | Aktion `start_charging` mit optionalem Feld `token_id` |
| `POST /v2/wallboxes/{sn}/phase-toggle?numberOfPhases=1\|3` | Beispiel sendet Body `{}`; dokumentiert sind nur `400`/`405`/`500` (`V2ResponseMessage`), kein Erfolgsfall | neue Aktion `set_phases` |
| `POST /v2/wallboxes/{sn}/unlock` | ohne Body; `200`/`400`/`500`: `V2ResponseMessage` | neuer Button „Kabel entriegeln“ je Wallbox |

Entscheidungen (mit dem Nutzer abgestimmt):
- **Phasen als Aktion, nicht als Select.** Die Wallbox meldet nicht, mit wie vielen Phasen gerade geladen wird. `phaseUsed` (live `L1_L2_L3`) ist die Phasenfolge der Installation. Ob die Wallbox umschalten kann (`405`), zeigt sich erst beim Umschalten. Ein `405` wird als verständlicher Fehler gemeldet: „Phase switching is not supported by this wallbox.“
- **Keine `*-sync`-Varianten.** Sie blockieren bis zu 60 s. Der Zustand kommt weiterhin über den Refresh nach der Aktion.
- Weil der Erfolgsfall von `phase-toggle` nicht dokumentiert ist, wird jede 2xx-Antwort akzeptiert (JSON, Text oder leer). Ein `V2ResponseMessage` ohne `ACCEPTED` gilt als Fehler.
- `_raise_if_not_accepted` gilt jetzt auch für `start-charging`, `stop-charging` und `unlock`. Ein `v2Wallbox` hat kein `acceptStatus` und bleibt unberührt.

Aktionen:
- `start_charging`: neues optionales Feld `token_id` (Text). Leer oder nur Leerzeichen bedeutet: ohne Token.
- `set_phases`: Felder `device_id` (Pflicht, Wallbox) und `phases` (Pflicht, Select `"1"`/`"3"`). Andere Werte → `ServiceValidationError("Please choose 1 or 3 phases.")`, bevor ein Request gesendet wird. Danach folgt ein Refresh.

Button je Wallbox: `unlock` (`translation_key` `unlock_cable`, Icon `mdi:ev-plug-type2`, unique ID `wallbox_{sn}_unlock_button`), danach folgt ein Refresh.

### Review Focus (Schritt 3)

1. **Wallbox kann nicht umschalten** (`405`). Erwartet wird ein `HomeAssistantError` mit dem Hinweis, dass Umschalten nicht unterstützt wird, nicht „Something really wrong happened“. Tests: `test_set_phases_not_supported`, `test_set_phases_service_errors`.
2. **Token-ID mit Sonderzeichen** (`&`, `=`, Leerzeichen). Erwartet wird, dass sie URL-kodiert wird und keinen weiteren Query-Parameter einschleust. Test: `test_start_charging_with_token_id`.
3. **Leeres `token_id`** aus der UI. Erwartet wird ein Start ohne `id`. Test: `test_start_charging_service_token_id`.
4. **Phasenzahl 2 oder Text**. Erwartet wird ein `ServiceValidationError` ohne Request. Test: `test_set_phases_service_invalid`.
5. **Entriegeln wird abgelehnt** (`REJECTED` mit HTTP 200, z. B. während des Ladens). Erwartet wird ein `HomeAssistantError`. Test: `test_unlock_button_error`.

### Task 3.1: API-Methoden

**Files:** `api.py`, `tests/conftest.py`, `test_api.py`

**Interfaces:**
- `async_set_wallbox_start_charging(serial_number: str, token_id: str | None = None) -> Any`
- `async_set_wallbox_stop_charging(serial_number: str) -> Any` (unverändert, plus `_raise_if_not_accepted`)
- `async_set_phases(serial_number: str, number_of_phases: int) -> Any`; bei anderen Werten als 1 und 3 wird `ValueError` geworfen
- `async_unlock_wallbox(serial_number: str) -> Any`

- [x] Failing Tests: `test_start_charging_with_token_id`, `test_set_phases_request`, `test_set_phases_invalid_value`, `test_set_phases_not_supported`, `test_unlock_wallbox_request`, `test_charging_actions_rejected_raise`
- [x] FAIL prüfen → implementieren → PASS prüfen
- [x] Commit `feat: add phase toggle, unlock and token start API calls`

### Task 3.2: Aktionen und Button

**Files:** `services.py`, `services.yaml`, `button.py`, `strings.json`, `translations/*.json`, `test_services.py`, `test_platforms.py`, README, `integration_mapping.md`, `quality_scale.yaml`

**Interfaces:**
- `SERVICE_SET_PHASES = "set_phases"` in `services.py`
- `WallboxActionButton(coordinator, serial, action="unlock")`
- `_handle_start_charging` und `_handle_stop_charging` nutzen `_refresh_after_action`, die Meldungen bleiben gleich.

- [x] Failing Tests: `test_start_charging_service_token_id`, `test_set_phases_service`, `test_set_phases_service_invalid`, `test_set_phases_service_errors`, `test_unlock_button`, `test_unlock_button_error`; Entitätsanzahl der Buttons 4 → 5
- [x] FAIL prüfen → implementieren → PASS prüfen
- [x] Vollständige Checks; README, `integration_mapping.md`, Evidence in `quality_scale.yaml` (`action-setup`, `docs-actions`)
- [x] Commit `feat: add set_phases action, token start and unlock button`
- [x] Live-Prüfung mit `./scripts/develop`, nur mitlesen. **Keine Aktion ausgelöst.** Ergebnis:
  - Die Aktion `set_phases` wird registriert, `start_charging` hat das neue Feld `token_id`.
  - Der Button „Kabel entriegeln“ wird je Wallbox angelegt und ist aktiviert.
  - Die Polls laufen weiter ohne Fehler. Es ging kein Request an `unlock` oder `phase-toggle`.
  - Offen, weil nur durch Auslösen prüfbar: der tatsächliche Erfolgs-Body von `phase-toggle`, ob die Wallbox umschalten kann (`405`) und wie sie ein Entriegeln während des Ladens ablehnt.

## Schritt 4: Ladestrombegrenzung

Ergebnis der Schema-Prüfung:

| Operation | Vertrag | Verwendung |
|---|---|---|
| `GET /v2/profiles/chargepointmaxprofilezero` | `200`: `v2Profile`; `404`, wenn es kein Profil gibt | Abfrage bei jedem Poll, Wert der Number |
| `POST /v2/profiles/chargepointmaxprofilezero` | Body `{"profileItems": [v2ProfileItem]}`; `200`: `v2Profile`, `202`: `V2ResponseMessage` | Setzen der Number |
| `DELETE /v2/profiles/{name}` | `200`/`404`/`500`: `V2ResponseMessage` | Button „Begrenzung aufheben“ |
| `GET /v2/configs/ocpp/status` | `200`: `{"status": ONLINE\|OFFLINE\|STOPPED\|PENDING, "lastHearbeat": ms}` | Sperre bei OCPP-Backend |

- `v2ProfileItem`: `maxCurrentOffered` in **mA**, `startTime`/`stopTime` als `HH:MM:SS` (Ende `24:00:00`), `daysOfWeek` (Pflicht, mindestens ein Tag) und optional `numberOfPhases`. `numberOfPhases` wird weggelassen, damit die Phasen unverändert bleiben.
- Das Profil gilt für die ganze Station (`socketNumber` 0) mit dem niedrigsten Stack-Level 0. Ein POST ersetzt alle Einträge.
- Live-Stand (nur gelesen): `chargepointmaxprofilezero` gibt `404` zurück, ein solches Profil existiert also nicht. Vorhanden ist nur das Systemprofil `MaxAvailableCurrentProfile` (`MAX_AVAILABLE_CURRENT`, 100 A, 3 Phasen, rund um die Uhr).

Entscheidungen (mit dem Nutzer abgestimmt):
- Number „Maximaler Ladestrom“ am Gerät KEBA System: 6 A bis zum höchsten `maxCurrent` der Wallboxen (in mA, ohne Wallboxen 32 A), Schritt 1 A. Ohne Profil ist der Wert `None`.
- Setzen schreibt genau einen Eintrag: `00:00:00`–`24:00:00`, alle 7 Tage. Danach folgt ein Refresh.
- Button „Begrenzung aufheben“ löscht das Profil über seinen `name`. Ohne Profil wird kein Request gesendet, es folgt nur ein Refresh.
- **Ein externes Lastmanagement per OCPP hat immer Vorrang.** Setzen und Aufheben werden mit `HomeAssistantError` abgelehnt, ohne Request, wenn
  1. der OCPP-Status nicht `STOPPED` ist oder sich nicht abfragen lässt,
  2. das Profil eine `ocppId` hat, also vom Backend angelegt wurde, oder
  3. das Profil Zeitfenster hat, also nicht genau ein Eintrag rund um die Uhr an allen 7 Tagen ist.
- Angezeigt wird immer der gerade gültige Eintrag: Wochentag und Uhrzeit in der Zeitzone von Home Assistant.
- OCPP-Profile mit höherem Stack-Level und `CHARGE_POINT_EXTERNAL_CONSTRAINTS` begrenzen nach den OCPP-Regeln ohnehin stärker. Der tatsächlich angebotene Strom ist weiterhin der vorhandene Sensor „Offered current“.

### Review Focus (Schritt 4)

1. **OCPP-Backend verbunden oder Status unbekannt.** Erwartet wird, dass weder POST noch DELETE gesendet werden und eine verständliche Meldung kommt. Tests: `test_write_block_reason`, `test_number_set_blocked`, `test_clear_button_blocked`.
2. **Profil mit Zeitfenstern** aus App oder OCPP. Erwartet wird ein Wert für das gerade gültige Fenster und kein Überschreiben. Tests: `test_active_limit`, `test_write_block_reason`.
3. **Fenster bis `24:00:00`** und ein Zeitpunkt außerhalb aller Fenster. Erwartet wird, dass `24:00:00` als Tagesende gilt und außerhalb aller Fenster `None` kommt. Test: `test_active_limit`.
4. **Kein Profil (`404`)**. Erwartet wird: Wert `None`, Setzen legt das Profil an, Aufheben sendet keinen Request. Tests: `test_number_value_and_set`, `test_clear_button`.
5. **Kaputtes Profil** (Items fehlen, sind keine Liste oder haben ungültige Zeiten). Erwartet wird `None` und eine Sperre statt einer Exception. Tests: `test_active_limit`, `test_write_block_reason`.

### Task 4.1: API und Coordinator

**Files:** `api.py`, `coordinator.py`, `tests/conftest.py`, `test_api.py`, `test_coordinator.py`

**Interfaces:**
- `async_get_max_current_profile() -> dict | None` (bereits committet)
- `async_set_max_current(current_a: int) -> Any` sendet `maxCurrentOffered = current_a * 1000`
- `async_delete_profile(name: str) -> Any` mit URL-kodiertem Namen
- `async_get_ocpp_status() -> str | None`
- `KebaDataUpdateCoordinator.max_current_profile: dict | None` und `ocpp_status: str | None`; bei Fehler jeweils `None`

- [x] Failing Tests für das Lesen des Profils → implementieren → Commit `feat: fetch station max current profile`
- [x] Live (nur gelesen): `404` ohne Profil, nur `MaxAvailableCurrentProfile` vorhanden
- [x] Failing Tests: `test_set_max_current_payload`, `test_delete_profile_request`, `test_profile_writes_rejected_raise`, `test_get_ocpp_status`, `test_wallbox_coordinator_ocpp_status`
- [x] FAIL prüfen → implementieren → PASS prüfen
- [x] Commit `feat: add max current profile write and OCPP status calls`

### Task 4.2: Number, Button und Sperrlogik

**Files:** neu `current_limit.py` und `number.py`; `button.py`, `__init__.py` (`Platform.NUMBER`), `strings.json`, `translations/*.json`, neu `test_current_limit.py`, `test_platforms.py`, README, `integration_mapping.md`, `quality_scale.yaml`

**Interfaces (`current_limit.py`):**
- `active_limit_a(profile: dict | None, now: datetime) -> float | None`
- `write_block_reason(profile: dict | None, ocpp_status: str | None) -> str | None`; `None` bedeutet: Schreiben ist erlaubt
- `max_limit_a(wallboxes: dict) -> int`
- `KebaMaxCurrentNumber(coordinator)`, `translation_key` `max_charging_current`, unique ID `{entry_id}_max_charging_current`
- `KebaClearCurrentLimitButton(coordinator)`, `translation_key` `clear_current_limit`, unique ID `{entry_id}_clear_current_limit_button`

- [x] Failing Tests: `test_active_limit`, `test_write_block_reason`, `test_max_limit`, `test_number_value_and_set`, `test_number_set_blocked`, `test_clear_button`, `test_clear_button_blocked`; Entitätsanzahl der Buttons und neue Plattform im Setup
- [x] FAIL prüfen → implementieren → PASS prüfen
- [x] Vollständige Checks; README, `integration_mapping.md`, Evidence in `quality_scale.yaml` (`parallel-updates`, `entity-translations`, `action-exceptions`)
- [x] Commit `feat: add station max charging current number`
- [x] Live-Prüfung mit `./scripts/develop`, nur mitlesen. **Nichts gesetzt oder aufgehoben.** Ergebnis:
  - Number „Maximaler Ladestrom“ und Button „Strombegrenzung aufheben“ werden angelegt. Die Number zeigt `unknown`, weil das Profil fehlt (`404`).
  - Der OCPP-Status ist `ONLINE`: Die Station hat ein verbundenes OCPP-Backend. **Setzen und Aufheben sind deshalb gesperrt**, wie vorgesehen.
  - Die OCPP-Sensoren zeigen Backend eingerichtet `on`, verbunden `on`, Status `online`, einen aktuellen Heartbeat und Version `OCPP_16_JSON`. Die Adresse ist gesetzt.
  - Die API liefert den Port und das Sicherheitsprofil als Strings (`"0"`). Die Integration verarbeitet beides.
- [x] Nacharbeit: `404` von `chargepointmaxprofilezero` bedeutet „kein Profil“ und erzeugt keine Fehlermeldung mehr im Debug-Log bei jedem Poll. Andere HTTP-Fehler werden weiter gemeldet. Tests: `test_get_max_current_profile_not_found`, `test_get_max_current_profile_other_http_error`.

### Task 4.3: OCPP-Sensoren (Nutzerwunsch)

Quellen: `GET /v2/configs/ocpp/status` (`V2HostStatus`: `status`, `lastHearbeat` in ms) und `GET /v2/configs/ocpp` (`V2ConfigurationResponse` mit `configs: [{key, value}]`).

- **Allowlist im API-Client:** übernommen werden nur `ocpp_version`, `ocpp_charge_point_id`, `ocpp_central_system_address`, `ocpp_central_system_port` und `ocpp_security_profile`. Geheimnisse wie `ocpp_central_system_authorization_key` und `ocpp_default_token_id` verlassen den Client nie, auch nicht ins Debug-Log.
- „Backend eingerichtet“ bedeutet: Status `ONLINE`, `OFFLINE` oder `PENDING`. Das ist dieselbe Regel wie bei der Sperre der Strombegrenzung.

Entitäten am Gerät KEBA System, alle mit `EntityCategory.DIAGNOSTIC`:

| Entität (`translation_key`) | Quelle | Details |
|---|---|---|
| Binary `ocpp_backend_configured` | `status` | `on`, wenn nicht `STOPPED`; `None`, wenn unbekannt |
| Binary `ocpp_connected`, CONNECTIVITY | `status` | `on` bei `ONLINE` |
| Sensor `ocpp_status`, ENUM | `status` | `online`, `offline`, `stopped`, `pending` |
| Sensor `ocpp_last_heartbeat`, TIMESTAMP | `lastHearbeat` | ms → UTC; `0` oder ungültig → `None` |
| Sensor `ocpp_version` | `ocpp_version` | Text |
| Sensor `ocpp_central_system` | Adresse und Port | `host:port`, ohne Port nur `host` |
| Sensor `ocpp_charge_point_id` | `ocpp_charge_point_id` | standardmäßig deaktiviert |
| Sensor `ocpp_security_profile` | `ocpp_security_profile` | 0–3, standardmäßig deaktiviert |

**Interfaces:**
- `async_get_ocpp_status() -> dict | None` liefert den ganzen `V2HostStatus`.
- `async_get_ocpp_config() -> dict[str, Any]` liefert nur die Allowlist.
- Coordinator: `ocpp_host_status: dict | None`, `ocpp_config: dict | None` und die Property `ocpp_status -> str | None`.

- [x] Failing Tests: `test_get_ocpp_status`, `test_get_ocpp_config_allowlist`, `test_wallbox_coordinator_ocpp`, `test_ocpp_sensors`, `test_ocpp_binary_sensors`; Entitätsanzahlen
- [x] FAIL prüfen → implementieren → PASS prüfen
- [x] Debug-Log des Coordinators um den OCPP-Status und die OCPP-Konfiguration ergänzen
- [x] Commit `feat: add OCPP backend sensors`

## Schritt 5: Preis und Verfügbarkeit

Ergebnis der Schema-Prüfung:

| Operation | Vertrag | Verwendung |
|---|---|---|
| `GET /v2/configs/system/price` | Erfolg: bloße Zahl (Beispiel `0.234`), kein 2xx-Schema dokumentiert; `400`: `V2ResponseMessage` | Abfrage bei jedem Poll des Wallbox-Coordinators |
| `POST /v2/wallboxes/{sn}/change-availability` | Body `V2AvailabilityState` `{"available": bool}`; `200`/`400`/`500`: `V2ResponseMessage` | Schalter „Verfügbar“ je Wallbox |

- Der Preis hat keine Währung. Die Einheit ist `<Währung von HA>/kWh`, wie bei den Sitzungskosten.
- Den Zustand der Verfügbarkeit liefert `state` der Wallbox: `UNAVAILABLE` heißt laut API „OUT OF ORDER as a result of change availability“. Jeder andere Text heißt verfügbar, ein fehlender Zustand unbekannt.
- Das Beispiel der API sendet `"true"` als String, das Schema verlangt `boolean`. Gesendet wird `boolean`.

Entscheidung (mit dem Nutzer abgestimmt): **OCPP hat auch hier Vorrang.** Schalten wird ohne Request mit `HomeAssistantError` abgelehnt, wenn der OCPP-Status nicht `STOPPED` ist oder unbekannt ist. Dafür wird die OCPP-Regel aus `write_block_reason` als `ocpp_block_reason(ocpp_status)` herausgelöst und von beiden genutzt.

### Review Focus (Schritt 5)

1. **Kein Preis eingestellt** (`400`) oder ein nicht numerischer Body. Erwartet wird `None` ohne `UpdateFailed`. Tests: `test_get_price`, `test_wallbox_coordinator_price`.
2. **Preis als Text** (`"0.234"`), weil kein Schema dokumentiert ist. Erwartet wird `0.234`. Test: `test_get_price`.
3. **OCPP-Backend eingerichtet oder Status unbekannt.** Erwartet wird, dass kein Request gesendet wird. Test: `test_availability_switch_blocked`.
4. **Wechsel wird abgelehnt** (`REJECTED`, z. B. während einer Ladesitzung). Erwartet wird ein `HomeAssistantError`. Test: `test_availability_switch_api_error`.
5. **Neue Wallbox im Betrieb.** Erwartet wird, dass der Schalter dynamisch hinzukommt. Test: `test_availability_switch_setup`.

### Task 5.1: API, Coordinator, Preissensor und Schalter

**Files:** `api.py`, `coordinator.py`, `current_limit.py`, `sensor.py`, neu `switch.py`, `__init__.py` (`Platform.SWITCH`), `strings.json`, `translations/*.json`, Tests, README, `integration_mapping.md`, `quality_scale.yaml`

**Interfaces:**
- `async_get_price() -> float | None`; `bool` gilt nicht als Zahl
- `async_set_availability(serial_number: str, *, available: bool) -> Any`
- `KebaDataUpdateCoordinator.price_per_kwh: float | None`
- `ocpp_block_reason(ocpp_status: str | None) -> str | None` in `current_limit.py`
- `KebaPriceSensor(coordinator)`, `translation_key` `price_per_kwh`, unique ID `{entry_id}_price_per_kwh`
- `KebaAvailabilitySwitch(coordinator, serial)`, `translation_key` `available`, unique ID `wallbox_{sn}_availability`

- [x] Failing Tests → FAIL prüfen → implementieren → PASS prüfen
- [x] Vollständige Checks und Doku
- [x] Commit `feat: add price sensor and availability switch`
- [x] Live-Prüfung mit `./scripts/develop`, nur mitlesen. **Nicht geschaltet.** Ergebnis:
  - `GET /v2/configs/system/price` liefert ohne eingestellten Preis `0` statt `400`. Der Sensor zeigt deshalb `0.0`, README und Mapping sind angepasst.
  - Der Schalter „Verfügbar“ wird angelegt und zeigt `on` (Zustand `IDLE`). Wegen des OCPP-Backends (`ONLINE`) ist Schalten gesperrt.
  - Keine Fehler im Log.
