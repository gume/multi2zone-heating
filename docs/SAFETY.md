# Multi2Zone Heating — safety and deployment

This document states where the integration sits in a heating plant's safety
chain, what it may and may not command, how it behaves when the pieces around
it fail, and what an installer must verify before it drives a real boiler.

**Status: not validated on real hardware.** The integration is at version 0.2.3,
has been exercised only against the ThermoBench simulator and the Home Assistant
test harness, and its configuration schema is explicitly still fluid
(`async_migrate_entry` accepts anything). Treat it as a supervisory controller
under observation, not as a safety device.

Related: [`PLAN.md`](PLAN.md) for the design, [`ARCHITECTURE.md`](ARCHITECTURE.md)
for the internals, [`TESTBED.md`](TESTBED.md) for the lab,
[`ADR/0001-restart-reconciliation.md`](ADR/0001-restart-reconciliation.md) for
the restart decision.

## 1. The safety boundary

The integration aggregates demand. It is one layer between room thermostats and
the switches that run the plant, and it is the only layer that can command
several devices at once — but it is never the layer that keeps the plant safe.

| The integration owns | The integration must never own |
|---|---|
| Aggregating room requests into circuit demand | Burner safety, flame supervision, overheat cut-out |
| Aggregating circuit demand into one boiler demand (MANAGED mode only) | Pressure and flow protection |
| Pump sequencing: preheat, managed overrun, stop when no room asks | Pump overrun as a hardware guarantee |
| Anti short-cycle for a boiler it commands | Anti short-cycle of the plant controller |
| Reporting disagreement between command and plant (parity) | Deciding that a disagreement is tolerable |
| Room inhibition when heat cannot be delivered | Frost protection |
| Restart behaviour of its own outputs | Dead-man protection of the plant |

Two consequences follow directly:

- **A device-side dead-man must exist.** If Home Assistant stops, nothing in
  this integration turns anything off. With HeatpumpsN that is the demand
  keep-alive described in §2. With a bare relay boiler it is nothing, and the
  burner keeps the last command indefinitely.
- **Never let this integration be the only path from demand to burner.** Any
  installation where removing Home Assistant leaves a burner able to fire
  against a stopped pump is out of scope.

## 2. What the plant itself provides

These are properties of the HeatpumpsN controller that the integration relies
on, taken from its documentation (`docs/CONTROLLERS.md` in the ThermoBench
project). They are *external* guarantees; the integration does not implement
them and must not be configured in a way that defeats them.

| Mechanism | Value | Consequence for this integration |
|---|---|---|
| Demand keep-alive | repeated `ON` refreshes demand; unrefreshed for **600 s** → demand dropped (error 1101), raw intent kept so the next `ON` re-arms instantly | A HA restart shorter than 600 s does not disturb the plant. The controller, not HA, is the dead-man. |
| Pump after-run | 300 s per circuit | An `OFF` from the integration is not the end of pump operation |
| Anti short-cycle | 180 s | The plant refuses an early restart regardless of what HA asks |
| Heater without a running pump | heater requested, no pump running for 600 s → heater off | A stopped pump is not a dry-fire |
| Warm-up flush, ΔT collapse, mixer limits, overshoot latch | see controller docs | Mixer behaviour is not this integration's business; it never writes the mixer |

Because the keep-alive is 600 s, **every timing the integration uses to declare
a fault must fit inside 600 s** — see §5.

## 3. What the integration writes

**Deployment position: the boiler stays `EXTERNAL`.** HeatpumpsN owns the boiler
switch by safety decision, so the integration observes it and never commands it.
`BoilerMode.MANAGED` remains supported and tested, but it is not the intended
deployment and nothing here assumes it.

Only entities the user explicitly bound in the config entry:

| Output | When |
|---|---|
| Boiler switch | Only in `BoilerMode.MANAGED`. In `EXTERNAL` mode `desired_on` is `None` and the switch is never written ([engine.py:280](../custom_components/multi2zone_heating/engine.py)) |
| Circuit switch (one per managed circuit) | When demand, preheat, or managed overrun requires it |
| Room gate switch/valve | Only if gates are configured. The gate path exists in code, but no gate is configured in the reference installation and it is not validated against hardware; a faulted gate is assumed open (§4) |
| Room inhibition switch | Reflects inhibit state, read by VTherm |
| Room heat-request switch | Written by the thermostat or by hand, not by the engine. It is the request source only when the room has no climate source; otherwise it is a passive actuator the thermostat cycles |

It never writes: the mixer, pump relays owned by another controller, DHW,
setpoints, or anything not bound in the entry.

## 4. Failure behaviour as implemented

Honest inventory, version 0.2.3. "Safe" below means "does not create heat
without demand or flow"; it does not mean "comfortable".

| Failure | Behaviour | Assessment |
|---|---|---|
| Boiler ignores `ON` (MANAGED only) | `COMMAND_FAILED` inhibit after `response_timeout_seconds` (120 s default); `binary_sensor.house_boiler_inhibition` on; parity reports | Good |
| Room request entity unavailable | `REQUEST_UNAVAILABLE` inhibit, demand drops | Good — fails cold |
| Entity state `unknown` after a restart | No command is issued while the state is unknown or unavailable; the health pass reports the condition | Fixed in 0.2.0 |
| Entity state unavailable | No command is issued; health `available=False`; boiler state `fault`; rooms inhibited; the reason names the entity | Fails quiet, and says so |
| Configured entity does not exist | Logged once as a warning and ignored, so an optional contact that was never created cannot stop the heating | Configuration mistake, not a plant fault |
| Command never lands | Retried `retry_count` times, then a latched health fault and one conflict event | Good, but latency scales with `command_timeout` — see §5 |
| Pump feedback disagrees with command | `feedback_mismatch` after `command_timeout`; `binary_sensor.<circuit>_healthy` off | Good if `feedback_entity_id` is configured |
| Gate faulted or unavailable | Assumed **open** (`effective_open`, [models.py:274](../custom_components/multi2zone_heating/models.py)) | Deliberate, revisited when gates ship |
| Boiler runs with no demand | `unexpected_on` → parity `UNEXPECTED_BOILER`, `binary_sensor.house_boiler_on_without_demand` | Good, reporting only |
| Room demands but never gets heat | `NO_DELIVERY` latch after `delivery_timeout` (300 s), room inhibited, retried after `no_delivery_retry` (600 s) | Good |
| Home Assistant crashes while commanding `ON` | Nothing turns it off | Covered only by the plant's 600 s keep-alive |
| Home Assistant restarted mid-heating | See §6 | Currently survivable, not by design |
| Entry reload / uninstall mid-cycle | Listeners detach, last command latches | Acceptable, the plant keep-alive still applies |
| Latched fault, then a restart | `EngineState` and `_health_faults` are in memory only — the latch disappears | Restart silently clears alarms |

## 5. Timing invariants

Configured under Settings → Devices → Multi2Zone → Configure → Timings, with the
defaults from [`models.py`](../custom_components/multi2zone_heating/models.py).

**Invariant 1 — the integration must complain before the plant gives up.**

```
command_timeout × retry_count  <  600 s   (the controller's keep-alive)
```

`command_timeout` is how long an unacknowledged command is considered in
flight; each expiry resends while retries remain, and when they run out the
integration latches a fault and stops resending
([coordinator.py:522](../custom_components/multi2zone_heating/coordinator.py)).
The alarm therefore appears after `command_timeout × retry_count`:

| `command_timeout` × `retry_count` | First alarm | Against the 600 s plant window |
|---|---|---|
| 330 × 3 | 990 s | Too late — the plant has already dropped demand |
| 30 × 3 (testbed) | 90 s | Fine |
| 5 × 3 (default) | 15 s | Fine |

An MQTT round trip to the controller is sub-second, so a large
`command_timeout` buys nothing. Note it doubles as the *feedback* mismatch
grace, so a large value also means "a pump whose feedback disagrees with its
command is tolerated for that long".

**Invariant 2 — keep-alive must be well inside the plant window.** Configure →
Keep-alive. Default `keep_alive_interval` 60 s, `keep_alive_targets: circuits`.
Set `circuits_and_boiler` or `all_managed` if the boiler switch is itself driven
by a keep-alive. Never raise the interval above ~300 s.

**Invariant 3 — anti short-cycle must be at least as strict at the plant.**
`min_on_seconds 300` / `min_off_seconds 180` in the integration allow roughly
7 starts per hour. If the boiler's own anti-cycling is stricter, the device
wins and the integration will log conflicts; that is the correct outcome, so
configure the device first and then match the integration to it.

**Invariant 4 — `startup_grace` is not implemented yet, and it is a deadline.**
It is declared as 10 s in `Timings` and read by no code, so nothing currently
suppresses outputs during startup. When [ADR/0001](ADR/0001-restart-reconciliation.md)
lands it becomes the *maximum wait* for inputs to become known, not a fixed
delay: control resumes the moment the inputs are up. A fixed delay would also
withhold the keep-alive, which is the one signal the plant needs to stay armed.

## 6. Restart behaviour

Measured on ThermoBench (2026-12-01), restarting HA core mid-heating with all
three pumps running and `house_state = heating`:

| Time | Event |
|---|---|
| +0.00 s | Referenced entities go `unavailable` |
| +0.00 s | `house_state` → `fault` (first pass ran with no plant data) |
| +0.00 s | Room heat-request switch: **off** when it is the request source (a request must start clean), restored from the registry when it is only an actuator |
| +0.50 s | Circuit switches `unknown` |
| +1.10 s | Circuit switches and pump feedback back from MQTT |
| +2.83 s | VTherm re-asserts the heat-request switch |
| +9.2 s | `house_state` → `cooldown` |
| +19.3 s | `house_state` → `heating` |

No relay transitioned and no heat was lost. That outcome depended on three
coincidences, none of them enforced:

1. the restart was shorter than `reconcile_interval` (5 s in the testbed), so
   the debounced refresh never observed "pumps on, demand off";
2. VTherm re-asserted its switch in 2.8 s;
3. the plant's own keep-alive is 600 s.

Operationally this means: **a HA restart of a few seconds to a few minutes is
safe to perform while heating, and nothing needs to be switched off first** —
provided the plant controller provides the keep-alive. Do not leave Home
Assistant down for longer than the keep-alive window during an upgrade or a
restore; at that point the plant stops on its own (by design, and safely).

What must not be done: turning the master *Automation* switch off "to be safe"
before a restart. That is not a hold — it actively commands every output off.

## 7. Commissioning checklist

Before letting the integration drive a real boiler, in this order:

1. **Keep the plant's own safety chain in place**: boiler thermostat, pressure
   or flow switch, overheat cut-out, pump overrun in the pump or boiler
   controller. Verify each one works with HA switched off.
2. **Confirm the dead-man**: with the plant heating, stop Home Assistant for
   longer than the keep-alive window and confirm the pumps and burner stop by
   themselves.
3. **Start in `BoilerMode.EXTERNAL`** on one circuit, and stay there for the
   reference installation: the integration then never writes the boiler and acts
   purely as observer plus circuit sequencer.
4. **Bind `feedback_entity_id`** for the boiler and for every managed circuit.
   Without feedback, health can only notice commands that do not land, not a
   pump that is dead while reporting `on`.
5. **Verify `command_timeout × retry_count < 600 s`**, and that a deliberately
   unreachable switch raises the health fault before the plant drops demand.
6. **Restart HA mid-heating** and check the timeline in §6 reproduces: no relay
   transitions, `house_state` returns to `heating`.
7. **Restart HA with MQTT stopped** and check the plant stops safely and the
   integration reports `fault` rather than commanding blindly.
8. **Watch the alarms for a full week** (§8) before considering `MANAGED` mode.
9. **Only then** hand the boiler to the integration, still with the hardware
   safety chain present.

## 8. Monitoring

Entities worth alerting on (names as created on the system device):

| Entity | Alert when | Meaning |
|---|---|---|
| `binary_sensor.house_parity_check` | on for > 10 min | Command and plant disagree |
| `sensor.house_parity_reasons` | contains `UNEXPECTED_BOILER` | Burner running with no demand |
| `binary_sensor.house_boiler_inhibition` | on while rooms demand heat | Heat is wanted and cannot be delivered |
| `binary_sensor.house_boiler_on_without_demand` | on | Parity detail for the boiler |
| `binary_sensor.<room>_demand` vs `_heating_active` | demand on, heating off for > `delivery_timeout` | Room is asking and getting nothing |
| `binary_sensor.<circuit>_healthy` | off | Circuit entity missing, faulted or not following |
| `sensor.<room>_reason` / `sensor.<room>_state` | `inhibited`, `no_delivery` | Why a room is not being heated |
| `sensor.house_state` | `fault` for more than a restart's worth of time | Missing or faulted plant data |

`multi2zone_heating.reconcile` forces an immediate evaluation;
`multi2zone_heating.reset_health` clears latched faults and command tracks
after a fault has been fixed.

## 9. Known gaps in this release

- No watchdog or dead-man of its own; it relies entirely on the plant (§2).
- No state persistence: user intent, latches and anti-short-cycle timers are
  in memory only, so a restart resets them and clears alarms silently.
- `startup_grace` declared but unimplemented (§5).
- The `Automation` and `Keep-alive` switches now report `on`/`off` (fixed in
  0.2.0), but their state is not persisted: toggling them lasts only until the
  next restart, when the config entry value returns.
- No gate is configured in the reference installation, so the gate path is
  unexercised in practice; before gates are used, the fail-open assumption in
  §4 must be revisited and validated against the real valve or TRV.
- The simulator stack runs with `HPN_HA_STUB=1`, which sends the circuit
  keep-alives itself. Bench results therefore say nothing about keep-alive
  expiry — set `HPN_HA_STUB=0` before drawing conclusions about §2.
