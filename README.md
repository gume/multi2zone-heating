# Multi2Zone Heating

A Home Assistant custom integration that aggregates the heat demand of many
rooms into a small number of heating circuits and one central boiler.

It is designed for installations where:

- each room has its own thermostat (VTherm or a generic thermostat),
- several rooms share a circuit,
- the circuit switches and the boiler are simple `switch` entities,
- VTherm must be inhibited when a room cannot be heated,
- the boiler may be managed by this integration or by an external controller.

The integration is intentionally small and deterministic.  The control model is
pure Python and is tested without Home Assistant.  The Home Assistant layer only
reads states, runs the engine and applies commands.

## Features

- Room → circuit → boiler demand aggregation.
- Managed and external (read-only) circuits.
- Managed or external boiler, with feedback and fault contacts.
- Per-room enable switch and per-room VTherm inhibition switch.
- Optional heat gates (switch/valve/`input_boolean`) per room, with multiple
  gates per room and fail-open fault handling.
- Health detection from availability, external fault/ready contacts, command
  acknowledgement and feedback mismatch.
- Parity diagnostics: heat without demand, demand without heat, unexpected
  boiler, stuck external overrun, gate fault.
- Keep-alive that re-asserts turn-on commands without ever sending turn-off.
- External pump-overrun support with pump feedback.
- Lovelace card in a separate repository.

## Requirements

- Home Assistant 2026.10 or newer (Python 3.14).
- VTherm 10.6.1 or newer if you use the `vtherm_inhibition` switch.

## Installation (HACS)

1. Add this repository as a custom repository in HACS (category: Integration).
2. Install **Multi2Zone Heating**.
3. Restart Home Assistant.
4. Add the integration in **Settings → Devices & services → Add integration**.

Until the first stable release the config schema may change between versions.
There is no migration code before 1.0.

## Configuration

Create the system, then open **Configure** to add:

1. **Boiler** — mode (`managed` or `external`), switch/feedback/fault/ready
   entities, minimum on/off times, off delay, response timeout.
2. **Circuits** — managed circuits need a switch entity; external circuits need
   a state entity and are display-only.  Per circuit: overrun mode and times,
   preheat time, optional feedback/fault/ready entities.
3. **Rooms** — circuit, where the heat request comes from, delivery timeout,
   enable default, inhibition backend.  A room asks in exactly one way: a climate
   entity (the next step asks for it, and for how to read it) or its own
   `switch.<room>_heat_request`.  With a climate the switch is created too, as a
   `Virtual heater` the thermostat cycles, and nothing reads it.
4. **Gates** — optional per-room heat blockers.  A gate is a `switch`, `valve`
   or `input_boolean`; an optional feedback entity improves fault detection.
5. **Timings** and **keep-alive**.

## Control model

Inputs:

- room `enabled` (the room enable switch),
- room `request` (thermostat demand),
- gate state/feedback,
- circuit and boiler state/feedback,
- health contacts and availability.

Derived:

```text
wants_heat   = enabled AND request_available AND request AND NOT manual_inhibit
path_healthy = circuit_healthy AND boiler_healthy
room.demand  = wants_heat AND path_healthy
room.heating = room.demand AND circuit_on AND boiler_on AND gate_open_effective
```

Aggregation:

```text
circuit.demand = any(room.demand on that circuit)
boiler.demand  = any(managed circuit.demand)
```

External circuits never contribute to `boiler.demand`.

Outputs:

- gate open/close commands,
- circuit switch commands (managed circuits only),
- boiler switch commands (managed boiler only),
- room inhibition signal (switch read by VTherm).

Inhibition is raised when a room is disabled, manually inhibited, its request
source is unavailable, its circuit or boiler is unhealthy, or demand exists but
heat is not delivered within `delivery_timeout`.

## Parity diagnostics

Parity is not inhibition.  It reports that the physical plant and the logical
demand disagree.

| Situation | Result |
|---|---|
| request off, gate closed, circuit on | no parity |
| request off, gate open or no gate, circuit on | `heat_without_demand` |
| request on, gate closed | `demand_without_heat`; inhibit after timeout |
| managed boiler on without demand | `unexpected_boiler` |
| external overrun longer than timeout | `external_overrun_stuck` |
| gate fault | `gate_fault`; gate assumed open |

Two things are deliberately not parity, because another controller owns them:

- an **external boiler** running without demand is that controller's business, so
  `unexpected_boiler` is raised for a managed boiler only;
- a circuit with `overrun_mode: external` whose pump keeps running after the
  command is off is a controller after-run, so no `feedback_mismatch` health
  fault is raised while the command is off.  Set `external_overrun_timeout`
  above the controller's after-run time to keep `external_overrun_stuck`
  meaningful.

The card shows parity badges and the integration fires `multi2zone_heating_parity`
events.

## VTherm wiring

VTherm is the room controller; this integration aggregates its demand into
circuits and the boiler and decides when a room must be inhibited.

- Each room exposes `switch.<room>_heat_request`, in one of two roles.
  When the room's heat request comes from a climate entity, this switch is a
  `Virtual heater`: VTherm needs a switch to cycle, so point VTherm's heater at
  it, but the integration reads the thermostat's own demand instead.  When the
  room's heat request comes from the switch, this switch *is* the request: `on`
  asks for heat and nothing else is consulted.  The `role` attribute says which,
  and the name follows it.
- `switch.<room>_heating` stays a plain user enable.  It is not a thermostat
  output: a thermostat that writes it would be turning the room off rather than
  asking for heat.
- Each room exposes `switch.<room>_inhibition`.  The switch is **on** when the
  room must be inhibited (disabled, manual, request unavailable, circuit or
  boiler fault, no delivery).
- In the VTherm configuration enable the `vtherm_inhibition` entity and select
  that switch as its inhibition source, with "source on = inhibited".
- Disable VTherm's own central-boiler feature when this integration owns the
  boiler, so two components never command the same boiler.
- Leave VTherm's own valve control off for VTherm builds where this integration
  manages the heat gates; the gates are intentionally invisible to VTherm.

The switch backend requires VTherm 10.6.1 or newer.  The optional `vtherm_api`
backend in the room configuration is reserved for a future release; the switch
backend is the default.

## Entities

System:

- `switch.<system>_automation` — the master switch.  Its position is stored in
  `.storage/multi2zone_heating.<entry_id>`, so a restart resumes with the switch
  where you left it instead of running the system once to find out
- `switch.<system>_keep_alive`
- `number.<system>_keep_alive_interval`
- `binary_sensor.<system>_boiler_inhibition`
- `binary_sensor.<system>_boiler_follows_demand`
- `binary_sensor.<system>_parity_check`
- `sensor.<system>_state`
- `sensor.<system>_boiler_state`
- `sensor.<system>_boiler_inhibit_reason`
- `sensor.<system>_parity_reasons`
- `sensor.<system>_external_circuits`

Room:

- `switch.<room>_heating` (enable)
- `switch.<room>_heat_request` (the heat request, or the virtual heater the
  thermostat cycles — see `role`)
- `switch.<room>_inhibition` (VTherm inhibition output / manual override)
- `binary_sensor.<room>_demand`
- `binary_sensor.<room>_heating_active`
- `binary_sensor.<room>_heat_matches_demand`
- `binary_sensor.<room>_gate_open`
- `binary_sensor.<room>_gate_check`
- `sensor.<room>_state`
- `sensor.<room>_reason`

Circuit:

- `binary_sensor.<circuit>_demand`
- `binary_sensor.<circuit>_active`
- `binary_sensor.<circuit>_healthy`
- `sensor.<circuit>_state`

External circuit:

- `binary_sensor.<external>_active`
- `sensor.<external>_state`

A problem binary sensor reads `OK` while it is off, so each one is named after
the check it performs and not after the fault it reports: `Gate check: OK`
instead of the misleading `Gate fault: OK`.  The names were reworded in 0.3.6;
an installation that already registered the entities keeps its old entity ids
and only sees the new friendly names.

## Services

- `multi2zone_heating.reconcile`
- `multi2zone_heating.reset_health`
- `multi2zone_heating.set_manual_inhibit`

## Card

The Lovelace card lives in
[`gume/multi2zone-heating-card`](https://github.com/gume/multi2zone-heating-card).
It reads the `multi2zone_heating/system` websocket command and subscribes to
`multi2zone_heating_updated` events.

## Brand images

`custom_components/multi2zone_heating/brand/` carries `icon.png` (256x256),
`logo.png` (512x256) and their `dark_` variants, which Home Assistant picks up
without any configuration.

The mark is drawn in [`docs/logo.svg`](docs/logo.svg): a hand-drawn orange disk
with a house painted on it in white, and inside the house a snowflake on the
left of a diagonal slash and a flame on the right. The full lockup with the
wordmark is [`docs/logo-lockup.svg`](docs/logo-lockup.svg); the four PNGs in
`brand/` are rendered from those two sources (`rsvg-convert`), with the dark
variants recolouring `#c66d31` to `#d08756`. The disk is `#c66d31` on light
backgrounds and `#d08756` on dark; the house, snowflake and flame stay white
in both.

The wordmark is the `Home` / `NET` lettering from the HomeNet firmware logo,
corner-smoothed, in the same orange as the disk (`#c66d31` light, `#d08756`
dark). The icons carry no text on purpose, because nothing is legible at
32 px.

## Development

```bash
uv run --python 3.14 --with pytest --with pytest-homeassistant-custom-component pytest
```

The pure engine tests need no Home Assistant installation.  See
[`docs/TEST_CASES.md`](docs/TEST_CASES.md) and
[`docs/HANDOVER.md`](docs/HANDOVER.md).  For the ThermoBench stack — tokens,
deploying into Home Assistant, patching entry options, wiring VTherm and
HeatpumpsN — see [`docs/TESTBED.md`](docs/TESTBED.md).

## Scope

Version 1 excludes DHW, cooling, weather compensation, boiler modulation and
scheduling.  Controllable gates are included; VTherm-controlled gates are a
future mode.
