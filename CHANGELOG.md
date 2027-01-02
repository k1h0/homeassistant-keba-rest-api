# Changelog

## Unreleased

- Requires Home Assistant 2026.12.3 or newer.
- Simpler setup: enter just the address or IP of your wallbox. Protocol and port
  are optional and default to `https` and `8443`, which you can change in the
  expert settings. Connection errors now show the address that was used.

## 1.0.0 – 2026-12-23

**Your KEBA wallbox, fully at home in Home Assistant.** ⚡

The first stable release turns your KeContact wallbox into a first-class
citizen of your smart home: watch every ampere, charge with the sun, switch
phases on the fly, and install firmware updates, all from one place.

### Highlights

- ☀️ **PV charging and boost:** follow the PV charging status and the time left,
  or go full power for as long as you like with a single action.
- 🔀 **Phase switching:** change between 1- and 3-phase charging from any
  automation, if your wallbox supports it.
- 🎚️ **Current limit:** cap the whole charging station with one number, and
  clear the limit with one button.
- 🔋 **Every session at a glance:** energy, duration, start, end, status, end
  reason, RFID token, and cost.
- 🚀 **Firmware updates:** install KEBA portal updates with progress and release
  notes. Updates started outside Home Assistant show up too.

### Also on board

- **Full control:** start and stop charging, optionally with an RFID token,
  unlock the cable, and take a wallbox out of service.
- **Deep insight:** power, energy, temperature, error code, current and voltage
  per phase, power factor, and price per kWh.
- **OCPP aware:** see the state of your backend. The integration never overrides
  its load management, and never reads its secrets into Home Assistant.
- **Built to last:** guided setup, reauthentication when credentials expire,
  support for several wallboxes, and English and German translations. Developed
  against the Home Assistant **Silver** quality scale rules, with over 95 % test
  coverage in every module.

### Good to know

- Requires Home Assistant 2026.12.2 or newer.
- What you can control depends on what your wallbox allows.
- This is an independent community project, not affiliated with KEBA.

See the [README](https://github.com/k1h0/homeassistant-keba-rest-api#readme)
for installation, all entities, and actions.
