# Test cases

Status legend:

- **A** — automated in this repository (pure engine, plant or in-process Home Assistant tests).
- **H** — planned, not yet automated.
- **S** — simulator / end-to-end test.
- **M** — manual dashboard check.

All automated tests run with:

```bash
uv run --python 3.14 --with pytest --with pytest-homeassistant-custom-component pytest
```

There are 32 pure tests (engine and fake plant) and 24 in-process Home Assistant tests.

## Aggregation

| ID | Scenario | Expected | Status |
|---|---|---|---|
| TC-01 | One enabled room requests heat, circuit and boiler are on. | Room `demand=true`, `heating=true`; circuit `demand=true`; boiler `demand=true`; system `heating`. | A |
| TC-02 | Two rooms share a circuit; one requests heat. | Circuit `demand=true`; boiler `demand=true`; the idle room has `demand=false`. | A |
| TC-03 | All rooms stop requesting. | Circuit `demand=false`; boiler `demand=false` after off delay; circuits off after overrun. | A/H |
| TC-04 | Two managed circuits; only one requests. | Only the requesting circuit is on; boiler `demand=true`. | A/H |
| TC-05 | Room enable switch is off. | `demand=false`, `heating=false`, `inhibit=true` with reason `disabled`; no circuit demand. | A |
| TC-06 | Request entity is unavailable. | `inhibit=true` with reason `request_unavailable`; no demand. | A |
| TC-07 | Circuit fault contact is on. | Rooms on that circuit inhibit with `circuit_fault`; circuit excluded from boiler demand; system `fault`. | A |
| TC-08 | Boiler fault contact is on. | All rooms inhibit with `boiler_fault`; system `fault`. | A |
| TC-09 | Manual inhibition switch is on. | `demand=false`, `inhibit=true` with reason `manual`. | A |

## Gates

| ID | Scenario | Expected | Status |
|---|---|---|---|
| TC-10 | Request on, gate closed, circuit and boiler on. | `demand=true`, `heating=false`, `demand_without_heat`; after `delivery_timeout` inhibit `no_delivery`. | A |
| TC-11 | Gate entity is unavailable or has a fault. | `gate_fault=true`; gate assumed open; `heating=true`; no inhibition; parity `gate_fault`. | A |
| TC-12 | Two gates in one room, one open. | Effective open; both commanded open; `heating=true`. | A |
| TC-13 | Gate command sent, gate stays closed past timeout. | `gate_fault=true`; fail-open; parity `gate_fault`. | A |
| TC-14 | Gate feedback disagrees with command. | Fault after timeout; fail-open; reported. | H |
| TC-15 | Gate has no feedback and no fault. | Gate is trusted; no false fault. | A |

## Parity

| ID | Scenario | Expected | Status |
|---|---|---|---|
| TC-16 | Request off, gate closed, circuit on. | No parity; no inhibition. | A |
| TC-17 | Request off, gate open, circuit and boiler on. | No inhibition; parity `heat_without_demand`; room `passive_heat`. | A |
| TC-18 | Request off, no gate, circuit and boiler on. | Parity `heat_without_demand`. | A |
| TC-19 | Disabled room, gate open, circuit on. | Inhibit `disabled` and parity `heat_without_demand`. | A |
| TC-20 | Boiler on without demand after off delay. | Parity `unexpected_boiler`; boiler state `cooldown`. | A |
| TC-21 | Managed circuit on without demand or overrun. | Parity `unexpected_circuit`. | H |
| TC-22 | External overrun still on after timeout. | Parity `external_overrun_stuck`; not a conflict. | A |

## Boiler and circuits

| ID | Scenario | Expected | Status |
|---|---|---|---|
| TC-23 | External boiler is off while demand exists. | Boiler inhibited with `external_off`; rooms inhibit `no_delivery` after timeout; no command sent. | A |
| TC-24 | External boiler is running. | `desired_on=null`; `external_on=true`; state `external`; no command. | A |
| TC-25 | Managed boiler minimum on time. | Boiler stays on for `min_on_seconds` after demand ends. | A |
| TC-26 | Managed boiler minimum off time. | Boiler stays off for `min_off_seconds` even when demand returns. | A |
| TC-27 | Managed circuit preheat. | Circuit stays off until the boiler runs or `preheat_seconds` elapses. | A |
| TC-28 | Managed overrun. | Circuit stays on for `overrun_seconds` after demand ends. | A |
| TC-29 | External overrun accepted. | Circuit on after demand ends is not a conflict; diagnostic after timeout. | A |
| TC-30 | Circuit feedback mismatch. | Health fault after `command_timeout`; rooms inhibit. | A |
| TC-31 | Boiler feedback mismatch. | Boiler inhibit `feedback_mismatch`; rooms inhibit after timeout. | H |

## External circuits

| ID | Scenario | Expected | Status |
|---|---|---|---|
| TC-32 | External circuit turns on. | No boiler demand, no managed circuit change, no room effect; displayed as `external`. | A |
| TC-33 | External circuit is unavailable. | Display `fault`; no control effect. | A |
| TC-34 | External circuit turns on while a managed circuit is idle. | Boiler stays off. | A |
| TC-35 | Keep-alive runs. | External circuit is never commanded. | A |

## Keep-alive

| ID | Scenario | Expected | Status |
|---|---|---|---|
| TC-36 | Keep-alive enabled, targets `circuits`. | Turn-on re-sent for circuits that should be on; boiler untouched. | A |
| TC-37 | Targets `circuits_and_boiler`. | Boiler turn-on also re-sent. | H |
| TC-38 | Targets `all_managed`. | Open gates also re-sent. | H |
| TC-39 | Device ignores keep-alive. | Health fault after retries; no turn-off is sent. | H |

## Request sources

| ID | Scenario | Expected | Status |
|---|---|---|---|
| TC-40 | VTherm `power_percent > 0`. | Request true. | H |
| TC-41 | VTherm `hvac_action=heating`, no power attribute. | Request true. | H |
| TC-42 | Generic thermostat `hvac_mode=heat` and current < target. | Request true. | H |
| TC-43 | Switch or `input_boolean` request source. | On = request. | A/H |
| TC-44 | Valve request source. | Open/opening/position > 0 = request. | H |
| TC-45 | Inverted request source. | Request is inverted. | H |

## Timing and recovery

| ID | Scenario | Expected | Status |
|---|---|---|---|
| TC-46 | Demand debounce. | Demand does not rise before `demand_debounce`. | A/H |
| TC-47 | Demand hold. | Demand stays true for `demand_hold` after request drops; no false `heat_without_demand`. | A |
| TC-48 | No-delivery latch. | Inhibit `no_delivery`; clears when heating resumes. | A |
| TC-49 | Health recovery. | Fault clears after `recovery_time` of good state. | H |
| TC-50 | Reset health service. | Latched faults clear immediately. | A |

## Configuration and UI

| ID | Scenario | Expected | Status |
|---|---|---|---|
| TC-51 | Create a system. | Entry created; options flow opens. | A |
| TC-52 | Add a managed circuit. | Circuit appears in options and entities. | A |
| TC-53 | Add an external circuit. | Read-only entities only; no switch command. | H |
| TC-54 | Add a room and a gate. | Room and gate entities; room selectable in options. | H |
| TC-55 | Delete a circuit with rooms. | Rooms referencing it are skipped with a warning; no crash. | H |
| TC-56 | Add a room without a managed circuit. | Options flow aborts with `no_managed_circuits`. | A |
| TC-57 | Websocket `multi2zone_heating/system`. | Payload contains rooms, circuits, external circuits, boiler and entity IDs. | A |
| TC-58 | Card renders. | Topology, states, demands, inhibitions, parity badges. | M |
| TC-59 | Card toggles room enable/inhibition. | HA services called; state updates. | M |
| TC-60 | Card shows external circuit. | Read-only style; no toggle. | M |

## VTherm integration

| ID | Scenario | Expected | Status |
|---|---|---|---|
| TC-61 | VTherm inhibition switch wired. | Switch on inhibits VTherm; switch off releases it. | S |
| TC-62 | VTherm central boiler disabled. | No conflict between VTherm and Multi2Zone. | S |
| TC-63 | Room disabled while VTherm requests. | VTherm inhibited; no circuit demand. | S |
| TC-64 | Circuit fault while VTherm requests. | VTherm inhibited; boiler demand drops. | S |
| TC-65 | Gate fault. | VTherm not inhibited; fault badge visible. | S |

## Simulator / E2E

| ID | Scenario | Expected | Status |
|---|---|---|---|
| TC-66 | Simulator starts with 5 rooms, 3 circuits. | Topology matches; all entities available. | S |
| TC-67 | Accelerated time. | Temperatures change visibly in minutes. | S |
| TC-68 | Outdoor temperature profile. | Heat loss responds to outdoor temperature. | S |
| TC-69 | Inject boiler fault. | Rooms inhibit; boiler inhibited; card shows fault. | S |
| TC-70 | Inject circuit fault. | Only that circuit's rooms inhibit. | S |
| TC-71 | Inject gate fault. | Gate assumed open; parity badge; no inhibition. | S |
| TC-72 | External circuit switched by simulator. | Boiler unaffected by Multi2Zone. | S |
| TC-73 | External boiler mode. | Multi2Zone reads boiler; no command. | S |
| TC-74 | Keep-alive against a slow device. | Turn-on re-sent; no turn-off. | S |
| TC-75 | Restart Home Assistant. | Config reloads; latches reset; no migration needed pre-1.0. | A |
