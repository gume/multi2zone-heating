# The HeatpumpsN demo scene

The scene this integration is developed against: the `heatpumpsn_house`
scenario of [ThermoBench](../../../ThermoBench), driven by the HeatpumpsN
controller, with three Versatile Thermostats in Home Assistant and the
Multi2Zone card on a dashboard.

`install.py` builds all of it from this folder; `entry.json` and
`dashboard.json` are the wiring it writes.  Everything below is what those files
mean.

## The plant

```
                     outside (-6 °C)
                          │
                       boiler1  ──────────────── supply manifold
                     │        │        │
              pump1  │  pump2 │  pump3 │                     return manifold
           ┌─────────┘        │        └─────────┐
     c1: rad_living          c2: rad_bed    ext: mixer1 → floor_bath
         rad_kitchen             rad_office        (mixer before the pump)
         rad_hall
     rooms: living, kitchen,   bedroom, office     bathroom
            hall
```

`ac_living` is an air-conditioning unit with its own thermostat; it is not part
of the water circuits.

**Ownership.** HeatpumpsN runs the plant: the boiler relay, the three pump
relays and the pulsing mixer motor.  It publishes those over MQTT and Home
Assistant sees them as `switch.heatpumpsn_controller_*`,
`binary_sensor.heatpumpsn_controller_*` and `sensor.heatpumpsn_controller_*`.
multi2zone never switches a pump itself: it drives the two radiator loops
(`switch.heatpumpsn_controller_heating_loop_1/2`), reads the boiler and the floor
loop, and feeds demand into the loops.

**Signals the scene gives the integration**

| Purpose | Entities |
| --- | --- |
| Loop switches (managed circuits) | `switch.heatpumpsn_controller_heating_loop_1`, `…_loop_2` |
| Pump feedback | `binary_sensor.heatpumpsn_controller_pump_1_running`, `…_pump_2_running` |
| Boiler state (external) | `binary_sensor.heatpumpsn_controller_heater_running` |
| External circuit | `switch.heatpumpsn_controller_floor_heating` |
| Mixer | `sensor.heatpumpsn_controller_mixer_position`, `…_mixed_temperature`, `…_mixer_target_position` |
| Plant temperatures | `sensor.heatpumpsn_controller_boiler_temperature`, `sensor.thermobench_heatpumpsn_house_pump{1,2,3}_flow_temp` / `_return_temp` |
| Room temperatures | `sensor.thermobench_heatpumpsn_house_<room>_temperature` |
| Radiators | `sensor.thermobench_heatpumpsn_house_rad_<room>_mean_temp`, `…_return_temp`, `…_heat_kw` |
| Floor | `sensor.thermobench_heatpumpsn_house_floor_bath_slab_temp`, `…_return_temp`, `…_heat_kw` |
| Outside | `sensor.thermobench_heatpumpsn_house_outside_temperature`, `…_outside_mean_temperature` |

The `thermobench_*` entities are published by the stack's Home Assistant bridge
from the simulator's REST API, one device per scenario, so a scenario switch
renames them all.

## The demo chain

```
VTherm (climate.living)  … regulates
      │  over_switch
      ▼
switch.living_heat_request        ← provided by multi2zone, one per room
      │
multi2zone_heating                … debounce, aggregate, inhibit, parity
      │
switch.heatpumpsn_controller_heating_loop_1     … the loop switch
      │
HeatpumpsN controller             … keeps the pump and the boiler running
      │
pump1 / boiler1                   … the plant heats the rooms
```

The thermostat is the only thing that decides a room's setpoint; multi2zone
turns the requests into loop and boiler demand; HeatpumpsN runs the hardware.
Inhibition travels the other way: because VTherm has no inhibition input, an
automation per room (`mz_inhibit_<room>`) turns the thermostat off when
`switch.<room>_inhibition` is on.

## Installing it

Prerequisites: ThermoBench running and reachable (the runtime API on
`localhost:8090`), the apps `simulator mqtt heatpumpsn homeassistant edge
screenshot` deployed, and the card built
(`multi2zone-heating-card/dist/multi2zone-heating-card.js`).

```bash
python3 test_environment/testbed/install.py            # everything
python3 test_environment/testbed/install.py --list     # the steps
python3 test_environment/testbed/install.py --only card    # one step
python3 test_environment/testbed/install.py --from card    # from here on
```

| Step | What it does |
| --- | --- |
| `scenario` | `POST /api/scenario?save=1&run=1` with `scenarios/heatpumpsn_house.yaml`, then checks the simulator's MQTT bridge and restarts the simulator app if it is not publishing |
| `wire` | `POST /rapi/ha/scripts/wire`: onboarding, the MQTT integration, the simulator entities, the HeatpumpsN entities and blueprint |
| `component` | uploads `custom_components/multi2zone_heating` into the HA config folder |
| `vtherm` | uploads the Versatile Thermostat 10.6.6 release (skipped when installed) |
| `restart` | stops and starts the Home Assistant app |
| `entry` | creates the `multi2zone_heating` entry through its config flow |
| `options` | stops HA, writes `entry.json` into the entry and the `trusted_networks` provider into `configuration.yaml`, starts HA |
| `card` | uploads the bundle, registers the resource (cache buster taken from the bundle hash), writes the dashboard and the two views |
| `thermostats` | creates one VTherm per room over the room's heat-request switch, then sets them to heat with a setpoint |
| `automations` | creates the inhibition automations over the REST API |
| `verify` | prints the states that matter and counts unavailable simulator entities |

Paths default to `../ThermoBench` and `../multi2zone-heating-card` next to this
repository; override with `--scenario` and `--card-bundle`.

## Two things that bite

1. **Storage is only written with HA stopped.** Home Assistant holds Lovelace
   resources, dashboards and config entry options in memory and flushes them on
   shutdown.  `options` and `card` therefore stop the app, write, and start it
   again.  Editing those files while it runs silently loses the edit.
2. **The simulator has to start after the broker.** Its MQTT bridge is created
   at boot; if the broker is not there yet the bridge never connects, and then
   every `thermobench_*` entity stays `unavailable` in HA even though the
   simulator answers on REST.  Check with

   ```bash
   curl -s -X POST localhost:8090/rapi/exec -H 'Content-Type: application/json' \
     -d '{"service":"mosquitto","cmd":"mosquitto_sub -t thermobench/heatpumpsn_house/status -C 1 -W 4"}'
   ```

   It must print `online`.  The `scenario` step does this check and restarts the
   simulator app when the topic is missing.

Also worth knowing: `python3 -m http.server`-style file writes are not the way
in — the stack's volumes are reached through `/rapi/file` and `/rapi/upload`, and
`POST /rapi/ha/scripts/bridge` spawns a one-shot bridge that takes over the
long-running one's MQTT session for a moment. It is harmless, but do not call it
in a loop.

## Looking at it

* dashboard: `http://ha.localhost:8090/multi2zone/heating` (`Schematic`) and
  `/multi2zone/details`
* a rendered screenshot:
  `curl -s -o shot.png 'localhost:8090/rapi/screenshot?url=http://homeassistant:8123/multi2zone/heating&width=1400&height=1200'`
* the component's own view of the world: `sensor.house_state`,
  `sensor.house_boiler_state`, `switch.<room>_heat_request`,
  `binary_sensor.<room>_demand`

## Known gaps in the scene

* No gates: the radiators are always open, so the component's gate outputs are
  unused here and the card draws no gate chip.
* No room valves: `rad_*` has no valve control, only heat output.
* The AC unit has no climate entity in the integration (separate work).
* `parity: heat_without_demand` appears transiently right after a request
  changes, because the boiler is external and HeatpumpsN keeps it running while
  the component debounces the new demand.
