# Simulator / demo scene requirements

This is the requirement list for the simulator and demo-scene project.  It
refines the draft adapter contract in `test_environment/README.md`.

The target environment is:

- a remote Home Assistant at `IP:port`,
- a custom simulation API at `IP:port` to drive the home's sensors and manage
  scenarios.

## 1. Plant to simulate

- 1 boiler, 2–3 managed circuits, 1 external circuit, 5–6 rooms.
- Boiler → circuits → rooms topology, with optional heat gates per room.
- Room thermal model: temperature, heat input, outdoor losses, thermal inertia.
- Configurable outdoor temperature profile (day/night curve) and manual override.
- Accelerated time: `1x–300x`, pause, resume, step forward.
- Boiler modes: managed, external, fault, unavailable, slow response.
- Circuit modes: managed, external, pump overrun, fault, unavailable.
- Gates: open/closed, position feedback, delayed movement, stuck valve,
  unreachable.
- Realistic pump overrun and boiler min-on/min-off behaviour.

## 2. Remote Home Assistant

- HA at `IP:port` with a long-lived token.
- One entity per simulated signal with stable names:
  - room temperature, target, request,
  - gate state/feedback,
  - circuit switch/feedback/fault,
  - boiler switch/feedback/fault,
  - outdoor temperature,
  - time scale, pause, scenario controls.
- VTherm thermostats per room, with the inhibition switch wired.
- A manifest/discovery endpoint or documented naming scheme so tests can map
  entities without guessing.
- Reset/reload/snapshot support.

## 3. Simulation API at `IP:port`

Token-authenticated, versioned API for:

- read full state: time, scenario, all entities, actuator states, faults;
- set room target/temperature, outdoor temperature, time scale;
- pause/resume/step/advance N seconds deterministically;
- inject and clear faults:
  - boiler fault / boiler off / feedback mismatch,
  - circuit fault / pump failure / feedback mismatch,
  - gate stuck open/closed / unreachable,
  - sensor unavailable,
  - external circuit on/off;
- drive external boiler/circuit/gate states directly;
- list/load/save/reset scenarios;
- health endpoint and command/event log with timestamps.

## 4. Test hooks

- Deterministic time advance for repeatable tests.
- Wait-for-condition / settle helpers.
- Scenario definitions matching our test cases (TC-01…TC-75).
- Stable IDs and API version so tests do not break on UI changes.

## 5. Demo scene

- Dashboard with the Multi2Zone card, VTherm cards and simulator controls.
- Manual controls for room targets, outdoor temperature, time scale, pause and
  fault injection.
- At least one managed boiler, one external boiler mode, one external circuit,
  mixed gates, and visible parity/fault states.
- Visible heat-up/cool-down within minutes at accelerated time.

## 6. What we need from the simulator project

- API base URL and auth token.
- Entity naming/manifest or discovery endpoint.
- Scenario schema and how to load one.
- Confirmation of which signals are settable vs read-only.
