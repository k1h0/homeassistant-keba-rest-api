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

- [ ] **Step 1: Failing Tests schreiben**
  - `test_error_code_sensor_values`: `errorCode="OVERHEAT"` ergibt `native_value == "overheat"`, Device-Class ENUM, und `"no_error"` steht in den Optionen.
  - `test_error_code_sensor_no_error_values`: `None`, fehlendes Feld, `0` und `""` ergeben jeweils `"no_error"`.
  - `test_error_code_sensor_unknown_value`: `"SOMETHING_NEW"` ergibt `None`.
  - `test_line_sensor_values`: Fixture-Lines `[{current: 15800, voltage: 231}, {15900, 229}, {16000, 230}]` ergeben `lineCurrent2 == 15.9` und `lineVoltage3 == 230`.
  - `test_line_sensor_missing_lines`: Ohne `lines` oder mit nur einer Line ergibt `lineCurrent3` den Wert `None`.
  - `test_line_and_power_factor_invalid_values`: `"bad"` ergibt `None`, und `totalPowerFactor=987` ergibt `98.7`.
  - `test_line_sensors_follow_phases_supported`: Bei `phasesSupported=1` erzeugt `_definitions_for` keine `lineCurrent2/3`- und `lineVoltage2/3`-Sensoren. Bei `3` oder fehlendem Wert werden alle angelegt.
  - `test_new_sensor_metadata`: Spannung und Leistungsfaktor haben `entity_registry_enabled_default is False`, und `translation_key`/`translation_placeholders` sind gesetzt (`{"line": "L2"}`).
  - In `test_platform_setup_and_dynamic_entities` die erwartete Sensoranzahl von 13 auf 21 anpassen (9 + 8 neue pro Wallbox + 4 System).
- [ ] **Step 2: Tests laufen lassen, FAIL erwartet**
  `pytest tests/components/integration_keba_rest_api/test_platforms.py -v`
- [ ] **Step 3: Implementieren.** Die Definitionen kommen in `SENSOR_DEFINITIONS`, das Mapping für `native_value` wird ergänzt. Translation-Keys: `error_code` (mit `state`-Übersetzungen für alle Optionen), `line_current` („Current {line}“ / „Strom {line}“), `line_voltage` („Voltage {line}“ / „Spannung {line}“), `power_factor`.
- [ ] **Step 4: Tests laufen lassen, PASS erwartet**
- [ ] **Step 5: Commit** `feat: add error code, per-phase and power factor sensors`

### Task 0.2: Binärsensoren für Autorisierung, Dauerverriegelung und Reservierung

**Files:**
- Modify: `custom_components/integration_keba_rest_api/binary_sensor.py`
- Modify: `strings.json`, `translations/en.json`, `translations/de.json`
- Modify: `tests/conftest.py` (`authorizationEnabled: True`, `permanentlyLocked: False`, `reserved: False`)
- Test: `tests/components/integration_keba_rest_api/test_platforms.py`

**Interfaces:**
- `WallboxBinarySensor.__init__` setzt `_attr_name` nur dann, wenn die Description keinen `translation_key` hat.

- [ ] **Step 1: Failing Tests schreiben**
  - `test_new_binary_sensors`: `authorizationEnabled` ist an, `permanentlyLocked` und `reserved` sind aus. Die beiden ersten haben die Kategorie `EntityCategory.DIAGNOSTIC`, und `translation_key` ist gesetzt.
  - In `test_platform_setup_and_dynamic_entities` die erwartete Anzahl der Binärsensoren von 2 auf 5 anpassen.
- [ ] **Step 2: Tests laufen lassen, FAIL erwartet**
- [ ] **Step 3: Drei Descriptions in `BINARY_SENSOR_DEFINITIONS` ergänzen, Übersetzungen hinzufügen**
- [ ] **Step 4: Vollständige Checks:** `ruff check .`, `mypy custom_components`, `pytest --cov=... --cov-report=term-missing`. Jedes Modul muss über 95 % liegen.
- [ ] **Step 5:** In `quality_scale.yaml` die Evidence von `entity-device-class` und `entity-disabled-by-default` aktualisieren. Den Status nur ändern, wenn die Regel vollständig erfüllt ist.
- [ ] **Step 6:** Die neuen Entitäten in der README-Entitätsliste dokumentieren und in `docs/keba-rest-api/integration_mapping.md` das Mapping ergänzen.
- [ ] **Step 7: Commit** `feat: add authorization, permanent lock and reservation binary sensors`

---

## Schritt 1 (Skizze): Sensoren für den Ladevorgang

- API: `GET /v2/sessions?offset=0&limit=1&orderField=SESSION_START_DATE&orderDir=DESC&filters=SOCKET_SERIAL_NUMBER=<sn>` liefert `V2SessionList`.
- Die Abfrage läuft im Coordinator pro Wallbox, und das Ergebnis liegt unter dem Schlüssel `lastSession` im Detail-Dict.
- Sensoren: Energie (`energyConsumedInKwh`, kWh), Dauer (`duration`, Einheit prüfen), Start/Ende (`startDate`/`endDate`, Timestamp in ms prüfen), `terminationReason` (ENUM), `tokenId`, `totalPrice`.
- Vorab zu klären: die Einheit von `energyConsumed` im Vergleich zu `energyConsumedInKwh`, das Format der Filter-Syntax und der Status-Enum.

## Schritt 2 (Skizze): PV-Status und Boost

- `GET /v2/configs/lmgmt/pvstatus` liefert `pvStatus` (ENUM `PVStatus`) und `timeLeftSec`.
- `POST /v2/configs/lmgmt/boost` mit Body `{"duration": <s>}` und `DELETE /v2/configs/lmgmt/boost`.
- Beides gilt für die ganze Ladestation, deshalb hängen die Entitäten am System-Device. Daraus werden ein Service `start_boost(duration)` und ein Button „Boost abbrechen“.
- Vorab zu klären: wie sich die Endpunkte verhalten, wenn PV deaktiviert ist (400/500?).

## Schritt 3 (Skizze): Ladesteuerung

- `POST /v2/wallboxes/{sn}/phase-toggle?numberOfPhases=1|3` wird ein Select. Bei `405` wird keine Entität angelegt.
- `start-charging?id=<token>` bekommt ein optionales Feld `token_id` im Service `start_charging`.
- `start-charging-sync` und `stop-charging-sync` liefern den Zustand (`V2StateResponse`) direkt zurück.
- `POST /v2/wallboxes/{sn}/unlock` wird ein Button „Kabel entriegeln“.

## Schritt 4 (Skizze): Ladestrombegrenzung

- `GET`/`POST /v2/profiles/chargepointmaxprofilezero` mit Body `{"profileItems": [v2ProfileItem]}` wird eine Number-Entität in A.
- Vorab zu klären: das Schema `v2ProfileItem` (Einheit A oder W, Zeitformat), die Antwort `202` und das Zusammenspiel mit dem Lastmanagement.

## Schritt 5 (Skizze, optional): Preis und Verfügbarkeit

- `GET /v2/configs/system/price` wird ein Sensor für den Preis pro kWh.
- `POST /v2/wallboxes/{sn}/change-availability` mit Body `{"available": bool}` wird ein Switch.
