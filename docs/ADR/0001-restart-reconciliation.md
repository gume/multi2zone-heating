# ADR 0001 — Restart reconciliation: withhold outputs until inputs are known

- **Status:** Proposed (design agreed, not implemented)
- **Date:** 2026-12-01
- **Deciders:** project owner, maintainer
- **Affects:** `coordinator.py`, `engine.py`, `models.py`, `binary_sensor.py`,
  testbed room configuration
- **Supersedes:** nothing

## Context

Home Assistant restarts while heating. Everything the integration reads comes
from other integrations — VTherm climate entities, MQTT switches and binary
sensors from HeatpumpsN, temperature sensors — and after a restart those
entities exist in a `unknown` or `unavailable` state for a moment, or not at
all.

Measured on ThermoBench on 2026-12-01, restarting core mid-heating with three
pumps running (full timeline in [`../SAFETY.md`](../SAFETY.md) §6):

- the first evaluation ran with no plant data and published `house_state = fault`;
- the room heat-request switch was recreated as `off`, because `heat_request`
  is an in-memory dict (`coordinator.py:109`) with no restore;
- circuit switches were `unknown` for 0.5 s;
- VTherm re-asserted the heat-request switch 2.8 s later;
- no relay transitioned.

That outcome was luck, not design. Three independent things saved it: the
restart was shorter than the 5 s `reconcile_interval`, so the debounced refresh
never saw "pumps on, demand off"; VTherm was quick; and the plant's own 600 s
demand keep-alive covered the gap.

Two concrete defects follow from the code:

1. `_apply_entity` treats an unknown state as a mismatch. `_is_on` returns
   `None` for `unknown` (`coordinator.py:215`), `None is False` is false, so the
   command is issued — quite possibly `turn_off`. Home Assistant drops only
   *unavailable* entities from a service call (`helpers/service.py`,
   `entity_candidates = [e for e in entity_candidates if e.available]`); an
   entity that is available with state `unknown` — which restored, push-based
   platforms are during that window — does receive it.
2. A room's demand source is the integration's own switch, and that switch is
   recreated as a defined `off`, not as unknown. `_request` even hard-codes its
   availability to `True` (`coordinator.py:236`). Any readiness check that asks
   "do I have all my inputs?" is satisfied by the very value that will stop the
   plant.

Additional context: `EngineState` and `_health_faults` are in memory only, so a
restart clears latches and anti-short-cycle timers; `Timings.startup_grace`
exists but is read by no code (`models.py:204`); and the plant controller
(HeatpumpsN) already enforces the dead-man — 600 s demand keep-alive with immediate
re-arm from kept intent, 300 s pump after-run, 180 s anti short-cycle.

A fixed start-up delay was considered and rejected during review: holding
outputs on a timer also withholds the keep-alive, which is the one signal the
controller needs to keep the circuits armed. Waiting for readiness is free;
waiting for a clock is not.

The home installation runs the boiler in `EXTERNAL` mode — HeatpumpsN owns the
boiler switch as a safety decision — so the boiler is observed, never commanded,
and `MANAGED` mode is not expected to be used there.

## Decision

**Adopt hold-until-ready, and do not persist state.**

1. **Do not persist room heating requests.** The request is the thermostat's
   intent, not the integration's. VTherm persists and re-asserts it; ours would
   be a duplicate that can resurrect stale intent after a long outage. Same for
   `EngineState` and latches. The only candidates for persistence are the boiler
   anti-short-cycle timestamps (`last_on_at` / `last_off_at`), deferred while the
   plant enforces its own anti-cycling.

2. **"Not ready" means withhold, never "off".** While an output's inputs are not
   known, the integration issues no command at all for that output — no
   `turn_on`, no `turn_off`, and no keep-alive re-assertion (which would
   re-publish the last decision, `coordinator.py:605`). It does not reuse
   `automation_enabled = False`, which is a real "command everything off" mode
   (`engine.py:254`, `engine.py:393`). The plant therefore keeps running on its
   own controller's authority, which is exactly the layer that has a dead-man.

3. **Readiness starts work immediately; the grace is a deadline, not a delay.**
   As soon as an output's inputs are known, that output is controlled normally.
   There is no fixed hold period: `Timings.startup_grace` only *bounds* the wait.
   If inputs are still unknown after it, the affected rooms and circuits are
   inhibited using the existing reasons and the condition is exposed as an
   entity. A fixed delay would postpone the keep-alive for no benefit and eats
   into the controller's 600 s window; a couple of seconds of silence while the
   plant keeps its last legitimate command is harmless, a deliberate 60 s of
   silence is not.

4. **Readiness is per output, not global.** A circuit may be commanded when its
   switch, its feedback and the requests of the rooms on it are known. Read-only
   external circuits (e.g. a floor loop the controller owns) must never gate
   commands — they are observation only.

5. **Never command an output whose current state is unknown.**
   `_apply_entity` gains `if actual is None: return`. This removes the race
   deterministically, independent of the grace window.

6. **While withheld, stay quiet.** No latch updates, no `NO_DELIVERY`, no parity
   reasons, no conflict events, no health faults. Restarts must not manufacture
   alarms — today every restart publishes `house_state = fault` for about 9 s.

7. **Demand comes from the thermostat, not from our own switch.** Rooms should
   be configured with `request_entity_id` pointing at the VTherm `climate` and
   `request_kind: climate`, so demand reflects VTherm's restored state. The
   internal heat-request switch stays available as the actuator VTherm drives,
   but it is not a second input: `coordinator._request` reads the request entity
   and never the switch, so a room has one answer. Since 0.3.0 the room's
   `request_source` makes that a choice in the form, the switch's name follows
   its role (`Virtual heater` when it is only an actuator, `Heat request` when it
   is the source), and choosing the switch clears any thermostat from the room so
   nothing stale can be read. Path B —
   the switch alone, for a thermostat that publishes no percentage — remains
   supported and is the case the `heat_request_known` fallback below belongs to:
   `heat_request` is marked *unknown until first written by VTherm*, which
   distinguishes "the thermostat said off" from "nobody has spoken yet"; after
   the deadline the observed state becomes authoritative.

8. **The boiler stays `EXTERNAL` in the home installation.** HeatpumpsN owns the
   boiler switch by safety decision, and the integration observes it. `MANAGED`
   remains supported and tested, but it is not the intended deployment, so the
   integration never has to reconcile a boiler command of its own — and the
   boiler timers of decision 1 stay irrelevant in practice.

## Alternatives considered

| Alternative | Why rejected |
|---|---|
| **Persist everything** (`RestoreEntity` + `Store`) | Works, but stores intent we do not own and can restore stale demand after an outage; larger blast radius than a readiness gate, and it hides the ordering problem instead of fixing it |
| **Command all outputs off until ready** | `OFF` is a command with consequences (cold house, needless cycles) and it stops a plant that would otherwise keep running safely; it is also indistinguishable from the existing automation-off mode |
| **Do nothing, rely on the plant keep-alive** | Survivable for a 3 s restart, but the unknown-state path can still publish `turn_off`, and the 600 s window is a coincidence of this controller, not a property of Home Assistant |
| **Make the whole integration fail-closed at startup** | Fails cold in winter and cannot be distinguished from a broken install |
| **Wait for `mqtt` via `after_dependencies`** | Orders config-entry setup only; entity *state* arrival is asynchronous, so it does not solve the `unknown` window |

## Consequences

**Good**

- A restart becomes a non-event: outputs are held, the plant keeps its last
  legitimate state, and the controller's own dead-man covers the gap.
- No restart-generated faults, so `fault` and `parity` become trustworthy
  signals.
- No new persistence to migrate; the config schema stays fluid without a
  restore-schema liability.
- The decision lives in the pure engine (`SystemInput` → `SystemDecision`), so
  it is testable without Home Assistant.

**Bad / accepted**

- If an input never comes up, heat is withheld for the deadline and then
  inhibited — the house is cold until the configuration is fixed. Accepted, on
  condition that it is announced (decision 3).
- Losing the boiler timers means at most one early restart per HA restart on a
  plant without its own anti-cycling. Moot in the home installation, where the
  boiler is `EXTERNAL` (decision 8); revisit if `MANAGED` is ever used against a
  plain relay.
- Rooms must be reconfigured to `request_kind: climate` for the full benefit;
  the `heat_request_known` fallback only bounds the problem.
- One more observable state (ready / withheld) for users to learn.

## Implementation notes

- `models.py`: `SystemInput.ready` (or per-circuit `known`), `RoomInput.request_known`,
  `SystemDecision.withheld`, and `Timings.startup_grace` reused as the wait
  deadline (10 s stays a reasonable default now that it no longer delays work).
- `engine.py`: while withheld, skip latch updates, parity and inhibit evaluation,
  and mark decisions withheld.
- `coordinator.py`: `_build_inputs` computes readiness from
  `_referenced_entities()`; `_apply_commands` and `_async_keep_alive` skip
  withheld decisions; `_apply_entity` returns early on `actual is None`.
- `binary_sensor.py`: `binary_sensor.house_ready` plus a reason attribute (and
  per-circuit readiness when it differs).
- `_request`: report unavailable for a `heat_request` that has never been
  written since startup.
- Tests: readiness truth table; "unknown state produces no command"; fake-clock
  retry exhaustion (`command_timeout × retry_count`) which is currently untested
  because the suite always uses `retry_count: 1`; a restart scenario asserting
  that no output write happens inside the grace window.

## References

- [`../SAFETY.md`](../SAFETY.md) — safety boundary, timing invariants, checklist.
- [`../PLAN.md`](../PLAN.md) §1, §3 — scope and non-goals.
- ThermoBench `docs/CONTROLLERS.md` — HeatpumpsN keep-alive, after-run,
  anti short-cycle, and the heater-without-pump rule.
