# Architecture

## Layers

```text
Home Assistant states
        │
        ▼
Coordinator  ── reads states, applies commands, tracks health, keep-alive
        │
        ▼
Engine (pure)  ── evaluate(config, state, inputs) -> decision + new state
        │
        ▼
Decision  ── room/circuit/boiler commands, inhibition, parity
        │
        ├── HA entities (switches, binary sensors, sensors, numbers)
        ├── diagnostics
        └── websocket payload for the Lovelace card
```

The engine has no Home Assistant imports.  The coordinator is the only layer
that knows about entity domains, services and the event bus.

## Data flow of one update

1. `_async_update_data()` is called by the coordinator interval, by a tracked
   state change, or by a service.
2. `_build_inputs()` reads the referenced entities:
   - boiler switch/feedback/fault/ready,
   - managed circuit switch/feedback/fault/ready,
   - room request entities,
   - gate switch/feedback,
   - external circuit state.
3. `evaluate()` computes the complete decision and the next latched state.
4. `_apply_commands()` sends turn-on/off (or open/close) commands.
   - A command is retried after `command_timeout`.
   - A missing platform service is logged as a health fault instead of
     crashing the update.
5. `_fire_events()` emits `multi2zone_heating_parity`,
   `multi2zone_heating_conflict` and `multi2zone_heating_updated`.
6. Entities render from `coordinator.data`; the card reads the websocket
   payload and listens to `multi2zone_heating_updated`.

## Latched state

`EngineState` holds only what cannot be derived from the current snapshot:

- room demand debounce/hold timestamps,
- no-delivery latch,
- circuit overrun timers and last on/off times,
- boiler minimum on/off timers and demand-off timestamp.

All timestamps are monotonic seconds supplied through `SystemInput.now`, so
the same engine can be replayed by tests and by the simulator.

## Health

`HealthState.ok` is the single health predicate:

```text
ok = available AND NOT fault AND feedback_ok
     AND external_fault is not True
     AND external_ready is not False
```

Sources:

- entity missing or `unavailable`,
- external fault/ready contacts,
- command acknowledgement timeout,
- switch/feedback mismatch after `command_timeout`.

A faulty managed circuit excludes its rooms from demand and from boiler
demand.  A faulty boiler inhibits all rooms.  A faulty gate fails open and is
reported but does not inhibit the room by itself.

## Command ownership

| Object | Managed | External |
|---|---|---|
| Boiler | integration sends switch commands | integration never commands; reads state/feedback |
| Circuit | integration sends switch commands | read-only display |
| Gate | integration sends open/close | not supported in v1 |
| Room inhibition | switch entity read by VTherm | optional VTherm API backend (future) |

## Configuration storage

The config entry stores plain JSON-compatible dictionaries in `entry.options`:

```text
boiler, circuits[], rooms[].gates[], timings, keep_alive, automation_enabled
```

`config.py` validates and converts them to immutable dataclasses.  Invalid or
orphaned rooms/gates are skipped rather than crashing the coordinator.  The
schema is not frozen before 1.0; `async_migrate_entry` is the future hook.

## Extension points

- `InhibitBackend.VTHERM_API` — call the VTherm service instead of a switch.
- `RequestSourceKind` — add new request sources in `_request()`.
- `OverrunMode` — add new overrun strategies in the engine.
- Gate `mode` — reserved for future VTherm-controlled gates.
- Websocket payload — keep it versioned before the card depends on new fields.
