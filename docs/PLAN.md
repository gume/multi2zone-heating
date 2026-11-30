# Multi2Zone Heating — design and plan

## 1. Idea

Many heating installations have one boiler, a few motorised circuits (zone
valves/pumps) and many rooms.  The boiler and the circuits are controlled by
simple switches; each room has its own thermostat, often VTherm.

The missing piece is the aggregation:

- a room must be able to ask for heat,
- rooms must be grouped into circuits,
- a circuit must run when any of its rooms asks for heat,
- the boiler must run when any managed circuit asks for heat,
- a room that cannot be heated must inhibit its thermostat.

This integration provides exactly that layer.  It does not replace VTherm, the
boiler safety, the pump overrun controller or the room thermostats.

## 2. Goals

1. Aggregate room demand to circuits and one boiler.
2. Feed VTherm inhibition (switch first, optional `vtherm_api` backend).
3. Keep the physical plant and the logical demand consistent, and report
   disagreements (parity) without confusing them with inhibition.
4. Detect faulty circuits, boilers and gates.
5. Be easy to configure from the Home Assistant UI.
6. Be deterministic and testable without Home Assistant.
7. Ship a simulator-based test lab and a Lovelace card.

## 3. Non-goals for v1

- DHW.
- Cooling.
- Weather compensation.
- Boiler modulation.
- Scheduling.
- Replacing boiler safety.
- VTherm-controlled gates (the schema reserves a mode for it).

## 4. Components

| Component | Responsibility |
|---|---|
| Pure model (`models.py`) | Immutable config, inputs, latches, decisions, enums. |
| Pure engine (`engine.py`) | One deterministic `evaluate(config, state, inputs)` call. |
| Coordinator | Reads HA states, builds inputs, runs the engine, applies commands, tracks health and keep-alive. |
| Config flow / options flow | Creates and edits the boiler, circuits, rooms, gates and timings. |
| Entities | Switches, binary sensors, sensors and numbers. |
| Websocket API | Topology and state payload for the card. |
| Card (separate repo) | Visualisation and manual controls. |
| Simulator (separate project) | Realistic plant and room model driven through its own token API. |

## 5. Control model

### 5.1 Inputs

| Signal | Meaning |
|---|---|
| `enabled` | User room enable switch. |
| `request` | Thermostat demand: VTherm `power_percent` / `valve_open_percent` / `hvac_action`, or a switch/binary sensor/valve. |
| `manual_inhibit` | User inhibition switch. |
| `gate.open` / `gate.feedback_open` | Actual gate state. |
| `circuit.on` / `circuit.feedback_on` | Circuit switch and feedback. |
| `boiler.on` / `boiler.feedback_on` | Boiler switch and feedback. |
| `health` | Availability, external fault/ready contacts, command acknowledgement, feedback match. |
| `external_circuit.on` | Read-only external circuit state. |

### 5.2 Derived signals

```text
wants_heat   = enabled AND request_available AND request AND NOT manual_inhibit
path_healthy = circuit_healthy AND boiler_healthy
room.demand  = wants_heat AND path_healthy
room.heating = room.demand AND circuit_on AND boiler_on AND gate_open_effective
```

`room.demand` is an internal signal.  It is **not** the circuit command and not
the gate command by definition; it is the input to the circuit aggregation.

### 5.3 Outputs

| Output | Meaning |
|---|---|
| `room.inhibit` | VTherm inhibition (switch on = inhibit). |
| `gate_cmd` | Open when `room.demand`, close otherwise. |
| `circuit_cmd` | Managed circuit on/off. |
| `boiler_cmd` | Managed boiler on/off. |
| Parity signals | Diagnostic only; never inhibition. |

### 5.4 Truth table

| Case | enabled | request | path | gate | circuit | boiler | demand | heating | inhibit | parity |
|---|---|---|---|---|---|---|---|---|---|---|
| Disabled | off | any | any | any | any | any | off | off | on (`disabled`) | if heat flows |
| Satisfied | on | off | ok | closed | on | on | off | off | off | none |
| Passive heat | on | off | ok | open / none | on | on | off | off | off | `heat_without_demand` |
| Waiting | on | on | ok | open | off | off | on | off | off | none |
| Heating | on | on | ok | open | on | on | on | on | off | none |
| Plant fault | on | on | fault | any | any | any | off | maybe | on (`circuit_fault` / `boiler_fault`) | if heat flows |
| Gate closed | on | on | ok | closed | on | on | on | off | on after `delivery_timeout` | `demand_without_heat` |
| Gate fault | on | on | ok | fault → open | on | on | on | on (assumed) | off | `gate_fault` |

## 6. Sequencing

1. Read all inputs.
2. Compute room demand and gate commands.
3. Aggregate circuit demand and boiler demand.
4. Decide boiler command with minimum on/off and off delay.
5. Decide circuit commands with preheat and overrun.
6. Compute room heating, inhibition and parity.
7. Apply commands and update latches.

Preheat keeps a managed circuit closed until the boiler is running or the
preheat window expires.  Managed overrun keeps the circuit on after demand ends.
External overrun is accepted when the pump feedback is still on; it becomes a
diagnostic after `external_overrun_timeout`.

## 7. Health and faults

| Detection | Source |
|---|---|
| Missing entity | Entity no longer exists. |
| Unavailable | `unavailable` / `unknown`. |
| Command not acknowledged | No matching state within `command_timeout`, after retries. |
| Feedback mismatch | Switch and feedback disagree after `command_timeout`. |
| External fault contact | Optional fault binary sensor. |
| External not ready | Optional ready binary sensor. |
| External boiler off | Demand exists but boiler stays off beyond `response_timeout`. |

Health is latched and recovers after `recovery_time` of consistent good state,
or by calling `multi2zone_heating.reset_health`.

A faulty circuit inhibits its rooms and is excluded from boiler demand.  A
faulty boiler inhibits all rooms.

## 8. External circuits

External circuits are topology/display objects:

- read-only state entity,
- optional health entity,
- no rooms,
- never in circuit demand,
- never in boiler demand,
- never commanded,
- never touched by keep-alive.

They exist so the card and diagnostics can show the complete plant.

## 9. Gates

A gate is a heat blocker managed by this integration.  It is not exposed to
VTherm.

- Zero, one or many gates per room.
- Entity domains: `switch`, `valve`, `input_boolean`.
- Optional feedback entity.
- A faulted gate is assumed open (fail-open), reported, and ignored for
  inhibition decisions.
- A gate is commanded open when `room.demand` is true.

The config schema keeps a `mode` field so a future `vtherm_controlled` mode can
be added without a schema break.

## 10. Boiler modes

| Mode | Command | Feedback | Behaviour |
|---|---|---|---|
| `managed` | Yes | Optional | Integration drives the switch. |
| `external` | No | Optional | Integration reads the boiler and still computes demand and inhibition. |

Boiler inhibition is a sensor only.  Reasons: `unavailable`, `fault`,
`external_off`, `command_failed`, `feedback_mismatch`.

## 11. Keep-alive

- `switch.<system>_keep_alive`.
- `number.<system>_keep_alive_interval` (default 60 s).
- Targets: `circuits` (default), `circuits_and_boiler`, `all_managed`.
- Re-sends turn-on/open only.
- Never re-sends off.
- Never touches external circuits.
- Does not create conflicts.

## 12. Parity

Parity is reported, not inhibited:

- `heat_without_demand` — request off but heat can flow (gate open or no gate).
- `demand_without_heat` — request on but heat is not delivered.
- `gate_fault` — commanded gate did not follow.
- `unexpected_boiler` — boiler on without demand.
- `external_overrun_stuck` — external pump still on after the timeout.
- `unexpected_circuit` — managed circuit on without demand or overrun.

Events: `multi2zone_heating_parity`, `multi2zone_heating_conflict`.

## 13. Entities

See the README for the full list.  The naming convention is:

- system: `switch.<system>_*`, `binary_sensor.<system>_*`, `sensor.<system>_*`
- room: `switch.<room>_heating`, `switch.<room>_inhibition`, ...
- circuit: `binary_sensor.<circuit>_*`, `sensor.<circuit>_state`
- external circuit: `binary_sensor.<external>_active`, `sensor.<external>_state`

## 14. Configuration UX

- Initial config flow: system name.
- Options flow:
  - Boiler.
  - Circuits: add/edit/delete.
  - Rooms: add/edit/delete, gates submenu.
  - Timings.
  - Keep-alive.
- Dynamic selection forms use labelled selectors, not raw menu keys.

## 15. Simulator and tests

Three layers:

1. **Pure engine tests** — no Home Assistant, fast, deterministic.
2. **In-process HA tests** — config flow, coordinator, entities, services.
3. **Simulator E2E** — an external simulator exposed to HA, driven through its
   token API and MCP during development.

The simulator is a separate project.  This repository only contains the adapter
contract and test cases.  The adapter must map:

- room temperatures,
- boiler/circuit/gate states,
- outdoor temperature,
- time scale / advance,
- fault injection,
- a manifest or discovery mechanism.

The HA demo scene is a configuration of the simulator, not a second simulator.

## 16. Milestones

| Milestone | Content | Status |
|---|---|---|
| M0 | Repos, folders, README, license, CI. | Done |
| M1 | Pure model + engine + truth-table tests. | Done (32 tests incl. fake plant) |
| M2 | HA coordinator, config flow, entities, services, websocket API. | Done; runtime-tested in-process |
| M3 | In-process HA test harness and integration tests. | Done (20 tests) |
| M4 | Simulator adapter and demo scene. | Blocked on simulator description |
| M5 | Card: topology, room/circuit/boiler state, parity badges. | Scaffold built; browser test pending |
| M6 | Docs, test-run records, handover, first release. | Docs done; release pending |

## 17. Migrations

Before 1.0 the schema may change freely.  At 1.0 the config entry, subentry
(if introduced), websocket payload and simulator adapter contract are frozen;
`async_migrate_entry` and migration tests are added before the first stable
release.
