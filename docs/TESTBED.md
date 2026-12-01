# ThermoBench testbed — operational notes

How to drive the ThermoBench stack from a machine that has only the published
port, plus the traps found the hard way.  Everything here is HTTP against
`http://localhost:8090`; no ssh and no docker CLI is needed or available.

## 1. What to reach

| What | URL |
|---|---|
| Simulator dashboard | `http://localhost:8090/` |
| Dashboard through the edge | `http://sim.localhost:8090/` |
| Home Assistant | `http://ha.localhost:8090/` |
| Simulator REST | `http://localhost:8090/api/*`, Swagger at `/docs` |
| Runtime API | `http://localhost:8090/rapi/*`, Swagger at `/rapi/docs` |
| Admin page (versions, logs, upgrade) | `http://localhost:8090/rapi/admin` |
| Event / command log | `GET /api/events` |

`curl` does not resolve `*.localhost`; browsers do.  For curl, send
`-H 'Host: ha.localhost'` (or `sim.localhost`) against the same port.

## 2. Home Assistant tokens expire

`POST /rapi/ha/onboard` returns a **short-lived** access token when the instance
is already onboarded (roughly 30 minutes).  Every long run ends in `401
Unauthorized`; mint a fresh one instead of debugging:

```bash
curl -s -X POST localhost:8090/rapi/ha/onboard \
  -H 'Content-Type: application/json' \
  -d '{"username":"thermobench","password":"thermobench"}' | jq -r .token
```

## 3. Deploying and upgrading apps

- `GET /rapi/versions` compares what each app folder declares with what the
  container was built from; `POST /rapi/upgrade` rebuilds just the stale ones.
- `POST /rapi/apps/<name>/deploy|up|down` drives one app; `POST /rapi/up` runs
  `compose up -d` for the stack.
- **Deploy `mqtt` and `homeassistant` before starting the simulator, or recreate
  it afterwards.**  The simulator only publishes MQTT when `TB_MQTT_HOST` is
  set, and that comes from the `mqtt` app fragment.  A stack started before the
  app has an empty value, every bridged entity stays `unavailable`, and the
  integration correctly reports `request_unavailable`.  `POST /rapi/up`
  recreates the simulator with the broker; a plain restart does not.

## 4. Installing files into Home Assistant

`POST /rapi/upload?path=volumes/homeassistant/...` writes one file (raw body) and
is enough for a custom component:

```bash
for f in $(cd custom_components/multi2zone_heating && find . -type f -name '*.py'); do
  curl -s -X POST "localhost:8090/rapi/upload?path=volumes/homeassistant/custom_components/multi2zone_heating/$f" \
       --data-binary "@custom_components/multi2zone_heating/$f"
done
curl -s -X POST -H "Authorization: Bearer $TOKEN" -H 'Host: ha.localhost' \
  -H 'Content-Type: application/json' -d '{}' \
  localhost:8090/api/services/homeassistant/restart
```

VTherm installs the same way: download the release zipball, then upload the
files under `custom_components/versatile_thermostat/` (82 files for 10.6.6).
Its requirements (`numpy`, `scipy`, `vtherm_api`) are installed by HA on start.

## 5. Configuring a config entry: patch storage while HA is stopped

Creating the entry through the flow API is easy:

```bash
POST /api/config/config_entries/flow {"handler":"multi2zone_heating"}
POST /api/config/config_entries/flow/<flow_id> {"system_name":"House"}
```

But **options must be written while Home Assistant is stopped**.  Editing
`volumes/homeassistant/.storage/core.config_entries` on a running instance is
overwritten when HA flushes its in-memory entries on restart:

```bash
curl -s -X POST localhost:8090/rapi/apps/homeassistant/down
# read the file, edit the entry's options, upload it back
curl -s -X POST localhost:8090/rapi/apps/homeassistant/up
```

Deleting a bad entry: `DELETE /api/config/config_entries/entry/<entry_id>`.
Listing: `GET /api/config/config_entries/entry`.

**Do not change a room's `id`.**  Unique ids are
`<entry_id>_room_<id>_<key>`, so a new id creates a parallel set of entities
(`switch.bedroom_heat_request_2`) and leaves the old ones unavailable; VTherm
then points at the stale entity and reports `unavailable` for the request.

## 6. Entity naming

| Source | Pattern | Example |
|---|---|---|
| Scenario components | `<scenario>_<component>_<field>` | `switch.thermobench_heatpumpsn_house_pump1_on` |
| Controller entities | `heatpumpsn_controller_*` | `switch.heatpumpsn_controller_heating_loop_1` |
| Integration, system | `<name>_*` | `sensor.house_state` |
| Integration, room | `<room name>_*` | `switch.living_heat_request` |

Availability is per entry: `{prefix}/{sim}/status` and
`{prefix}/{sim}/components/<component>/status`, combined with
`availability_mode: all`.  One vanished component no longer hides the plant.

## 7. Wiring the demo

- Outdoor temperature: the `outside` component publishes
  `sensor.<sim>_outside_temperature`; use it as VTherm's external temperature
  instead of inventing one.
- HeatpumpsN owns the pumps and the heater.  Point multi2zone's **circuits** at
  `switch.heatpumpsn_controller_heating_loop_*` and run the **boiler in external
  mode**, reading `binary_sensor.heatpumpsn_controller_heater_running`.
- HeatpumpsN keeps a circuit's pump for **300 s** after demand ends
  (`docs/CONTROLLERS.md`).  Use `overrun_mode: external` on those circuits and
  set `external_overrun_timeout` above the after-run, otherwise the run-on is
  reported as `external_overrun_stuck`.
- Set `HPN_HA_STUB=0` once Home Assistant (multi2zone's keep-alive) sends the
  loop ON repetitions.  With the stub on it publishes its own burst at connect.
- multi2zone's keep-alive is what satisfies the controller's 600 s demand
  timeout; verify with
  `mosquitto_sub -t 'heatpumpsn/controller/cmd/#' -v` inside the `mosquitto`
  container (repeated `heating_loop_N ON` every keep-alive interval).

## 8. VTherm config flow, by API

Required steps, in order: `main` (two pages: name + cycle + temperature probe,
then external temperature probe + min/max/step), `type`
(`underlying_entity_ids` = the room's heat-request switch), `tpi`
(`use_tpi_central_config: false`, then coefficients), `advanced`
(`use_advanced_central_config: false`, then the safety values), optionally
`presets` (`use_presets_central_config: false`), then `finalize`.

Two traps:

- `safety_delay_min: 0` with `safety_min_on_percent: 0` puts the thermostat
  straight into safety mode and it never heats.  Use e.g. `60` / `0.5`.
  Watch for `feature_safety_manager ... Set it into safety mode` in the log.
- `cycle_min: 5` means the underlying switch only re-evaluates every five
  minutes; use `1` while testing so the plant reacts visibly.

VTherm has **no inhibition-switch input**.  Inhibition is delivered by an
inhibition plugin through `vtherm_api`; for a demo, mirror
`switch.<room>_inhibition` onto `climate.set_hvac_mode` with an automation.

## 9. Simulator side

- `POST /api/scenario?run=1&save=1` loads a scenario and writes it to
  `scenarios/`; without `save=1` it lives in memory only.
- Restarting the container (or a stack upgrade) reloads `TB_SCENARIO`, i.e.
  `demo_house`.  Re-upload your scene afterwards.
- Deterministic runs: `POST /api/sim/stop` then `POST /api/sim/step
  {"steps": N}`.  Live mode is needed for anything that depends on MQTT.
- `POST /api/events?limit=N`-style reads (`GET /api/events`) show every control
  change with `source`, `sim_time` and the previous value — the fastest way to
  see who drives what.

## 10. Running the component's tests

```bash
uv run --python 3.14 --with pytest --with pytest-homeassistant-custom-component pytest
```

## 11. Installing the Lovelace card

The card is a separate repository (`gume/multi2zone-heating-card`); its built
bundle is committed as `dist/multi2zone-heating-card.js`.

Three files, written **while Home Assistant is stopped** (same rule as entry
options, section 5):

1. the bundle → `volumes/homeassistant/www/multi2zone-heating-card.js`
   (served as `/local/multi2zone-heating-card.js`);
2. `.storage/lovelace_resources` — add
   `{"id": "<any unique id>", "url": "/local/multi2zone-heating-card.js?v=<hash>",
   "type": "module"}` to `data.items`, where `<hash>` is a digest of the bundle
   (the installer uses the first 8 hex digits of its SHA-256);
3. a dashboard — an entry in `.storage/lovelace_dashboards`
   (`id`, `title`, `icon`, `mode: "storage"`, `url_path`,
   `show_in_sidebar: true`) plus `.storage/lovelace.<id>` holding
   `{"data": {"config": {"views": [...]}}}` with
   `{"type": "custom:multi2zone-heating-card", "title": "Heating"}` as a card.

Start HA again and open `http://ha.localhost:8090/<url_path>`; the dashboard
also appears in the sidebar.

The card does not scrape entities: it calls the websocket command
`multi2zone_heating/system` and subscribes to `multi2zone_heating_updated`.  To
check the data source without a browser, run a websocket probe inside the HA
container:

```bash
# upload a small aiohttp script, then:
curl -s -X POST localhost:8090/rapi/exec -H 'Content-Type: application/json' \
  -d '{"service":"homeassistant","cmd":"python3 /config/www/ws_probe.py <token>"}'
```

A healthy answer lists `system`, `boiler`, `circuits`, `external_circuits`,
`rooms` (each with its `entities` map) and `keep_alive`.

## 12. Screenshots

Both halves are installed here.

```bash
# once: the playwright chromium service
curl -s -X POST localhost:8090/rapi/deploy \
  -H 'Content-Type: application/json' -d '{"apps":["screenshot"]}'

# any page; `full=1` is the whole scroll, width/height the viewport
curl -s -o shot.png \
  'localhost:8090/rapi/screenshot?url=http://homeassistant:8123/multi2zone/heating&width=1400&height=1200'
```

Each PNG is also left in `volumes/shots/` on the host.

Three details decide whether the image is useful:

* **URLs are rewritten.** The agent turns `localhost:8090/...` into
  `http://simulator:8080/...`, so a dashboard has to be addressed by container
  name: `http://homeassistant:8123/<path>`.
* **HA has to know the caller.** `configuration.yaml` carries a
  `trusted_networks` provider for the stack network (`172.22.0.0/16` —
  `thermobench-screenshot` shows up in the HA log as `172.22.0.9`) with
  `allow_bypass_login: true`. It is listed **first**: the frontend logs in with
  the first provider, and with only the password provider in front the shot is
  the login page. Password login still exists as the second provider. Change
  either the subnet or the order only while HA is stopped, then restart the app.
  `/rapi/ha/onboard` keeps working, so tokens are unaffected.
* **Wait for the page.** The service waits 2.5 s after `load`. A dashboard that
  is still booting renders half its cards; if a card looks empty, shoot again
  (the second run hits a warm frontend).

### Hover states

`/rapi/screenshot` cannot move a mouse, so bubbles and tooltips need a real
driver. Playwright's chromium is on this machine
(`~/.cache/ms-playwright/chromium-1208/chrome-linux64/chrome`) and Node 24 has a
global `WebSocket`, so no package is needed: launch chromium with
`--headless=new --host-resolver-rules="MAP ha.localhost 127.0.0.1"
--remote-debugging-port=9333`, connect to the page target from `/json/list`,
`Page.navigate`, `Input.dispatchMouseEvent` (`type: "mouseMoved"`) at the point
of interest, then `Page.captureScreenshot`. Delete the profile directory between
runs or the browser serves the previous bundle.

### States the scene does not reach

A card branch can need a value the running scene never produces — the mixer only
reports 40–85 % while the HeatpumpsN controller is regulating, and the clamp for a
return hotter than the forward needs a faulty probe. Two ways in:

* the plant: `POST /api/components/<cid>/controls/<name>` writes a simulator
  control (`mixer1` has `pulse_open` / `pulse_close`, `boiler1` has
  `heat_request`, `on` and `setpoint`); `GET /api/components` lists them all;
* Home Assistant: `POST /api/states/<entity_id>` replaces an entity state, so a
  sensor can be pinned for one screenshot. MQTT republishes every few ticks and
  overwrites it, so repeat the write in the background while the browser boots.

Neither survives: the next tick or publish restores the real value.

## 13. The schematic card

`custom:multi2zone-heating-diagram` (same bundle as the list card, version
0.3.0) draws the hydraulic topology: heat source at the top, supply and return
manifolds, one column per circuit with its pump (and the pulse mixer of an
external circuit), each emitter between the lines, each room to the right of its
emitter. There is no separate loop switch box — the pump is the switch, and its
bubble carries the switch and circuit facts.

Topology comes from `multi2zone_heating/system`. Readings come from the entities
named in the card configuration, because the payload does not know which sensor
measures what. The dashboard's card is the reference configuration for this
scenario:

* `outdoor` — `…_outside_temperature`
* `heat_source.entities` — `sensor.heatpumpsn_controller_boiler_temperature`,
  the boiler supply temperature and power
* `circuits.c1.pump` / `.flow` → `pump_1_running` / `pump1_flow`, likewise `c2`
* `circuits.ext.mixer` → mixer position, mixed temperature and target, plus
  `rooms: ["bathroom"]` for the floor loop's room, which the system does not own
* `rooms.<id>.climate` — the VTherm entity; `.emitter` — the radiator or slab
  sensor; `.entities` — extra readings for the bubble
* `entity_prefix` — stripped from entity names in bubbles

Hovering any box opens a bubble with every fact; clicking it opens more-info. A
loop that carries water is animated in the colour of its water, a running pump
turns a ring around itself, and an emitter in use is washed in the same colour.

The layout rules behind that are tested without a browser, in the card
repository: `npm test` compiles `src/diagram.ts` and runs `tests/diagram.test.js`
(34 cases — water colour, the return clamp, the pump as switch, flow paths and
speed, emitter wash, mixer opening, geometry inside the drawing). What those
tests do not cover is the drawing itself: how it looks and moves here is a
screenshot, not an assertion.

`/local` files are served with a 31-day cache, so a new bundle needs a new
`?v=` on the resource — that is a storage patch, so it needs the stop/start
cycle from section 5.  `install.py --only card` does it for you and derives the
query from the hash of the bundle it just uploaded, so a rebuild is never served
stale.

## 14. Rebuilding the whole scene

Everything above, in order and idempotently, is
[`test_environment/testbed/install.py`](../test_environment/testbed/install.py):

```bash
python3 test_environment/testbed/install.py          # the whole scene
python3 test_environment/testbed/install.py --list   # the steps
```

[`test_environment/testbed/README.md`](../test_environment/testbed/README.md)
describes the plant, the entity map and the demo chain; `entry.json` and
`dashboard.json` next to it are the wiring it writes.

Two failures this scene hits, both worth knowing before debugging anything
else:

* **Boot order.** The simulator creates its MQTT bridge at startup.  If it
  starts before the broker — a fresh deploy, or a restart while mosquitto is
  down — the bridge never connects and *every* `thermobench_*` entity sits at
  `unavailable` in HA while the REST API looks perfectly healthy.  Verify with
  `mosquitto_sub -t thermobench/heatpumpsn_house/status` (expect `online`;
  `/rapi/exec` on the `mosquitto` service is enough), then restart the
  `simulator` app.
* **Two bridges, one client id.** `POST /rapi/ha/scripts/bridge` execs a
  one-shot bridge inside the `ha-bridge` container, which takes over the running
  bridge's MQTT session and can leave the status topic flapping.  Call it once
  when you need it, never in a loop.



