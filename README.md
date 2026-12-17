# Keba Rest-API Integration for Home Assistant

KEBA ist ein international taetiges Technologieunternehmen und bietet unter
anderem Wallboxen der Produktfamilie KeContact an ([KEBA](https://www.keba.com/en/home)).
Diese Custom-Integration verbindet eine KEBA-Wallbox ueber ihre REST-API mit
Home Assistant, liest Statusdaten aus und ermoeglicht Start und Stopp von
Ladevorgaengen sowie Portal-Firmwareupdates, sofern die Wallbox diese
unterstuetzt.

**Hinweis:** Diese Integration ist ein unabhaengiges Community-Projekt. Sie
wird nicht von KEBA entwickelt oder unterstuetzt; zwischen KEBA und dem
Entwickler dieser Integration besteht keinerlei Beziehung.

## Why?

Diese Integration ermoeglicht es, eine Keba Wallbox direkt in Home Assistant
einzubinden, Statusdaten auszulesen und Steuerfunktionen wie Start/Stop von
Ladevorgaengen zu nutzen.

## What?

### API-Endpunkte der Wallbox

- Basis-URL der Wallbox-API: `https://[URL or IP address of wallbox]:8443`
- API-Dokumentation der Wallbox: `https://[URL or IP address of wallbox]:8443/docs`

### Funktionsumfang der Integration

- Authentifizierung per Username/Passwort mit JWT Login und Token-Refresh.
- Abruf aller Wallboxen sowie detaillierter Wallbox-Daten.
- Steuerung von Ladevorgaengen (Start/Stop), sofern von der Wallbox erlaubt.
- Anzeige und Installation von Portal-Firmwareupdates als systemweite Update-Entity
	inklusive Fortschritt und begrenzter Fehlerdiagnose ueber die KEBA-Update-Logs.
- Home-Assistant-konformer Config Flow mit Reauth-Unterstuetzung.

Firmwareupdates benoetigen die KEBA-Portalunterstuetzung. Die Entity kann eine
Aktualisierung nur anbieten, wenn die Portalbeschreibung eine eindeutig
erkennbare Versionsnummer enthaelt. Die vollstaendige Beschreibung wird als
Release Notes angezeigt. Lokale `.keb`-Uploads und das automatische Entfernen
von Update-Locks werden derzeit nicht unterstuetzt.

### Aktionen

Die Integration stellt folgende Home-Assistant-Aktionen bereit:

| Aktion | Beschreibung | Pflichtfeld |
| -- | -- | -- |
| `integration_keba_rest_api.fetch_data` | Ruft die Daten der ausgewaehlten Wallbox sofort erneut ab. | `device_id`: die KEBA-Wallbox, deren Daten aktualisiert werden sollen. |
| `integration_keba_rest_api.start_charging` | Fordert die ausgewaehlte Wallbox zum Starten des Ladevorgangs auf und aktualisiert anschliessend ihre Daten. | `device_id`: die KEBA-Wallbox, an der der Ladevorgang gestartet werden soll. |
| `integration_keba_rest_api.stop_charging` | Fordert die ausgewaehlte Wallbox zum Stoppen des Ladevorgangs auf und aktualisiert anschliessend ihre Daten. | `device_id`: die KEBA-Wallbox, an der der Ladevorgang gestoppt werden soll. |

Waehle bei jeder Aktion ein Geraet dieser Integration als Ziel aus. Die
Aktionen verwenden die Wallbox als Geraeteziel; eine Seriennummer muss nicht
manuell angegeben werden.

### Projektstruktur (Auszug)

Datei/Ordner | Zweck
-- | --
`custom_components/integration_keba_rest_api/` | Kern der Integration (API-Client, Entities, Coordinator, Services, Config Flow)
`custom_components/integration_keba_rest_api/services.yaml` | Service-Beschreibungen fuer Home Assistant
`custom_components/integration_keba_rest_api/translations/` | Uebersetzungen (u. a. Deutsch/Englisch)
`config/` | Lokale Testkonfiguration fuer Entwicklung
`scripts/` | Hilfsskripte fuer Setup, Entwicklung und Linting

## Installation

### Voraussetzungen

1. Home Assistant 2026.12.2 oder neuer.
2. Die KEBA-Wallbox muss von Home Assistant aus unter
   `https://<host-oder-ip>:8443` erreichbar sein. Halte die URL, den
   Benutzernamen und das Passwort fuer die Einrichtung bereit.

### Installation (Marketplace)

Der Marketplace ist unter **Einstellungen > Marketplace** verfuegbar.

1. Marketplace in Home Assistant oeffnen.
1. Nach **Keba Rest-API Integration** suchen.
1. Die Integration auswaehlen und **Herunterladen** bzw. **Installieren** starten.
1. Wenn die Integration noch nicht im Katalog erscheint, den nachstehenden
   Repository-Link in der Marketplace-Oberflaeche verwenden.

[![Repository im Home-Assistant-Marketplace oeffnen](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=k1h0&repository=homeassistant-keba-rest-api&category=integration)

Bei dem Link werden weitere Einstellungen fuer die Nutzung des Repositories
angezeigt, falls es noch nicht im Katalog enthalten ist.

### Installation (manuell)

1. Dieses Repository herunterladen oder klonen.
1. Ordner `custom_components/integration_keba_rest_api` nach
	`<config>/custom_components/integration_keba_rest_api` kopieren.
1. Home Assistant neu starten.

### Einrichtung in Home Assistant

1. `Einstellungen -> Geraete & Dienste -> Integration hinzufuegen`.
1. `Keba Rest-API Integration` auswaehlen.
1. Folgende Felder ausfuellen:
	- URL: `https://[URL or IP address of wallbox]:8443`
	- Benutzername
	- Passwort
1. Einrichtung abschliessen.

Hinweis:
Falls ein selbstsigniertes Zertifikat genutzt wird, versucht der Client bei
Zertifikatsfehlern einmalig einen Fallback ohne SSL-Verifikation.

## Optionen

Die Optionen erreichst du in Home Assistant unter
**Einstellungen > Geraete & Dienste > Keba Rest-API Integration > Konfigurieren**.

### Charging action confirmation timeout

Legt fest, wie lange in Sekunden auf die Bestaetigung einer Ladeaktion gewartet
wird. Der Wert kann von 5 bis 600 Sekunden gewaehlt werden; der Standardwert
betraegt 60 Sekunden.

## Integration entfernen

1. Entferne in Home Assistant unter **Einstellungen > Geraete & Dienste** den
   Konfigurationseintrag **Keba Rest-API Integration**.
2. Entferne danach die Integrationsdateien:
   - Bei einer Marketplace-Installation: Oeffne die Integration im Marketplace
     und waehle **Entfernen**.
   - Bei einer manuellen Installation: Loesche den Ordner
     `custom_components/integration_keba_rest_api` aus deinem Home-Assistant-
     Konfigurationsverzeichnis.
3. Starte Home Assistant neu.

Das Entfernen des Konfigurationseintrags loescht die in Home Assistant
gespeicherten Verbindungsdaten. Eine weitere Bereinigung an der Wallbox oder
bei KEBA ist nicht erforderlich. Wenn du das Custom Repository nur fuer diese
Integration zum Marketplace hinzugefuegt hast, kannst du es dort ebenfalls
entfernen.

