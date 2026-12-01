# Handover

## Current state

- Repositories created locally and (after the first push) on GitHub:
  - `gume/multi2zone-heating` — integration.
  - `gume/multi2zone-heating-card` — Lovelace card.
- Pure control model and engine implemented.
- 34 pure tests pass (engine and fake plant).
- 26 in-process Home Assistant tests pass:
  - config flow and options flow, including validation errors,
  - coordinator command application, feedback mismatch, keep-alive,
    automation disable, services, diagnostics and websocket payload,
  - closed loop against the in-process fake plant.
- Home Assistant integration implemented:
  - config flow and options flow,
  - coordinator with state listeners, command application, health tracking,
    keep-alive and events,
  - switches, binary sensors, sensors and numbers,
  - diagnostics,
  - services,
  - websocket API for the card.
- Card scaffold implemented and built in the card repository.
- Documentation: `PLAN.md`, `ARCHITECTURE.md`, `TEST_CASES.md`, `HANDOVER.md`.

## Repository layout

```text
custom_components/multi2zone_heating/
  __init__.py          integration setup, lazy HA imports
  const.py             constants and defaults
  models.py            pure dataclasses and enums
  engine.py            pure evaluate() control engine
  config.py            config entry -> SystemConfig
  coordinator.py       HA state I/O, commands, health, keep-alive
  config_flow.py       UI configuration
  entity.py            device/entity base classes
  switch.py            automation, keep-alive, room enable/inhibit
  binary_sensor.py     demand, heating, gate, circuit, boiler, parity
  sensor.py            state and reason sensors
  number.py            keep-alive interval
  diagnostics.py       diagnostics dump
  services.py          reconcile, reset_health, set_manual_inhibit
  services.yaml        the fields those three services take (names are in
                       translations/en.json)
  websocket_api.py     card payload
  translations/en.json UI strings
tests/
  conftest.py          HA test plugin and cleanup baseline
  helpers.py           pure-engine builders
  test_engine_truth_table.py
  test_engine_sequencing.py
  test_config_flow.py  config/options flow runtime
  test_coordinator.py  coordinator, entities, services, diagnostics, websocket
  test_fake_plant.py   in-process plant unit tests
  test_closed_loop.py  plant -> HA -> coordinator -> plant
docs/
  PLAN.md              design and milestones
  ARCHITECTURE.md      layers, data flow, health and ownership
  TEST_CASES.md        TC-01..TC-75
  TESTBED.md           ThermoBench operational notes (tokens, deploy, wiring)
  HANDOVER.md          this file
test_environment/
  README.md            adapter contract
  SIMULATOR_REQUIREMENTS.md
```

## How to run

```bash
cd /home/gume/Work/multi2zone-heating
uv run --python 3.14 --with pytest --with pytest-homeassistant-custom-component pytest
python3.14 -m compileall -q custom_components tests
```

The HA tests run in-process with `pytest-homeassistant-custom-component`
(Home Assistant 2026.10.4).  Docker and a remote HA instance are not required for
these tests; they are still required for the simulator E2E lab.

## What is tested

- Demand aggregation.
- Enable/disable, manual inhibit, request unavailable.
- Circuit and boiler health faults.
- Gate open/closed/fault/multiple gates/command timeout.
- Parity cases: heat without demand, demand without heat, gate fault,
  unexpected boiler, external overrun stuck.
- Managed overrun, external overrun, preheat.
- External boiler off/running.
- Boiler minimum on/off.
- External circuits are display-only.
- Demand debounce/hold and no-delivery latch.
- Automation disabled stops all managed outputs.
- HA config/options flow creation and validation errors.
- Coordinator commands, entity states, diagnostics and websocket payload.
- Circuit feedback mismatch and gate feedback mismatch after acknowledgement.
- Keep-alive re-sends turn-on only and never touches external circuits.
- `set_manual_inhibit` and `reset_health` services.

## What is not tested yet

- VTherm integration against a real VTherm instance.
- Card rendering and interaction in a browser.
- Simulator adapter and remote HA E2E.
- Health recovery timing beyond the immediate fault/recovery path.
- Boiler feedback mismatch and keep-alive target variants.
- Migration, intentionally deferred until 1.0.

## Stop point

Development paused here while waiting for the simulator server and remote Home
Assistant.  Both repositories are committed and pushed:

- integration `main` = latest commit, CI green, latest release `v0.2.0`.
- card `main` = `7ea963c`, build green, latest release `v0.1.1`.

Resume plan when the server is reachable:

1. Get the simulator base URL, token, entity naming and scenario schema.
2. Implement the HTTP adapter behind the `test_environment/` contract and point
   the fake plant's interface at it (`advance`, faults, `sync`).
3. Load the demo scene on the remote HA and run TC-66…TC-75.
4. Then browser-test the card and wire VTherm against the real instance.

## Known gaps / next work

1. **HA runtime test harness** — done
   - `pytest-homeassistant-custom-component` is installed by the test command.
   - Config flow, options flow, coordinator, entities, services, diagnostics and
     websocket payload are tested in-process.

2. **Simulator adapter** — blocked
   - Waiting for the base simulator description and token API.
   - Adapter contract is drafted in `test_environment/`.
   - Add a demo scene configuration in HA once the API is known.

3. **Card** — working, browser testing pending
   - Lit + Vite build, websocket payload, event subscription, topology,
     room/circuit/boiler state, parity badges, per-gate state, external
     circuits, room toggles and the visual editor are implemented.
   - Browser rendering and a system picker in the editor are next.

4. **VTherm** — wiring documented, runtime pending
   - `vtherm_inhibition` switch wiring is documented in the README.
   - Optional `vtherm_api` backend is reserved but not implemented.
   - Test with a real VTherm instance.

5. **Health** — core done
   - Per-gate command timeout and feedback mismatch are implemented and tested.
   - Circuit feedback mismatch is tested.
   - Recovery-time tests and boiler feedback mismatch are still open.

6. **Config flow polish** — done
   - Managed/external boiler and circuit validation.
   - Rooms are restricted to managed circuits.
   - Deleting a circuit with rooms is refused with the blocking room names.
   - Field help (`data_description`) for every form.

7. **Release** — ongoing
   - Tagged releases: `v0.1.0` … `v0.2.0`.
   - Card releases: `v0.1.0`, `v0.1.1`.
   - Add HACS validation once the default-branch integration list is ready.
   - Freeze schema only at 1.0; add migrations then.

## Design decisions to preserve

- `room.demand` is internal, not a physical output.
- Request off + circuit on is **not** inhibition; it is parity, unless the gate
  is closed.
- Faulted gates fail open and are ignored for inhibition.
- External circuits never affect demand or boiler decisions.
- External boiler mode never commands the boiler.
- Boiler inhibition is a sensor only.
- Keep-alive never sends off and never touches external circuits.
- Parity and conflict are separate concepts.
