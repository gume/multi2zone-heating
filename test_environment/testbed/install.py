#!/usr/bin/env python3
"""Install the HeatpumpsN demo scene on a ThermoBench stack.

Everything this needs is in this folder: the config entry wiring (``entry.json``),
the dashboard (``dashboard.json``), and the steps below.  Run it from anywhere:

    python3 test_environment/testbed/install.py
    python3 test_environment/testbed/install.py --from vtherm      # resume
    python3 test_environment/testbed/install.py --list

Steps, in order:
  scenario  load scenarios/heatpumpsn_house.yaml and start it
  wire      POST /rapi/ha/scripts/wire (MQTT integration, simulator entities)
  component upload custom_components/multi2zone_heating
  vtherm    upload the Versatile Thermostat release (only if missing)
  restart   restart the Home Assistant app so the components load
  entry     create the multi2zone_heating config entry (config flow)
  options   stop HA, write entry.json into the entry, restart
  card      upload the card bundle, register it, write the dashboard
  thermostats create the three VTherm entries over the heat-request switches
  automations create the inhibition automations (REST)
  verify    print the entity states that matter

Notes learned the hard way, see README.md:
  * Lovelace storage and config entry options are only written while HA is
    stopped, otherwise HA flushes its in-memory copy over the edit;
  * the simulator container has to be started *after* the broker, otherwise its
    MQTT bridge never connects and every simulator entity stays unavailable.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import sys
import time
import urllib.error
import urllib.request
import zipfile

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parents[1]
BASE = "http://localhost:8090"

STEPS = [
    "scenario",
    "wire",
    "component",
    "vtherm",
    "restart",
    "entry",
    "options",
    "card",
    "thermostats",
    "automations",
    "verify",
]

VTHERM_VERSION = "10.6.6"
VTHERM_ZIP = (
    "https://github.com/jmcollin78/versatile_thermostat/releases/download/"
    f"{VTHERM_VERSION}/versatile_thermostat.zip"
)

HA_DIR = "volumes/homeassistant"


# --- plumbing ----------------------------------------------------------------


def log(message: str) -> None:
    print(f"[install] {message}", flush=True)


class Stack:
    """The ThermoBench runtime API plus the Home Assistant API behind it."""

    def __init__(self, base: str, token: str | None = None) -> None:
        self.base = base.rstrip("/")
        self._token = token

    # runtime API -------------------------------------------------------
    def runtime(self, path: str, body: dict | None = None, method: str | None = None,
                timeout: int = 240):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(
            self.base + path,
            data=data,
            method=method or ("POST" if data is not None else "GET"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode()
            return json.loads(raw) if raw.strip() else {}

    def read_file(self, path: str) -> bytes | None:
        try:
            out = self.runtime(f"/rapi/file?path={urllib.request.quote(path)}")
        except urllib.error.HTTPError:
            return None
        content = out.get("content")
        return content.encode() if isinstance(content, str) else None

    def write_file(self, path: str, payload: bytes) -> int:
        req = urllib.request.Request(
            self.base + f"/rapi/upload?path={urllib.request.quote(path)}",
            data=payload,
            method="POST",
            headers={"Content-Type": "application/octet-stream"},
        )
        with urllib.request.urlopen(req, timeout=120) as resp:
            return resp.status

    def exec_in(self, service: str, cmd: str, timeout: int = 90) -> dict:
        return self.runtime("/rapi/exec", {"service": service, "cmd": cmd},
                            timeout=timeout)

    # Home Assistant API ------------------------------------------------
    def token(self) -> str:
        if not self._token:
            out = self.runtime(
                "/rapi/ha/onboard",
                {"username": "thermobench", "password": "thermobench"},
                timeout=180,
            )
            self._token = out["token"]
        return self._token

    def ha(self, path: str, body: dict | None = None, method: str | None = None,
           headers: dict | None = None, timeout: int = 120, retries: int = 2):
        data = json.dumps(body).encode() if body is not None else None
        for attempt in range(retries + 1):
            req = urllib.request.Request(
                self.base + path,
                data=data,
                method=method or ("POST" if data is not None else "GET"),
                headers={
                    "Authorization": f"Bearer {self.token()}",
                    "Host": "ha.localhost",
                    "Content-Type": "application/json",
                    **(headers or {}),
                },
            )
            try:
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    raw = resp.read().decode()
                    return json.loads(raw) if raw.strip() else {}
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode()
                if exc.code == 401 and attempt < retries:
                    self._token = None
                    continue
                raise RuntimeError(f"{path} -> {exc.code}: {detail[:400]}") from None
        raise RuntimeError(f"{path} failed")

    def states(self) -> dict[str, dict]:
        return {state["entity_id"]: state for state in self.ha("/api/states")}

    def wait_ready(self, timeout: float = 240) -> None:
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                self._token = None
                self.ha("/api/config", retries=0)
                return
            except Exception:
                time.sleep(5)
        raise RuntimeError("Home Assistant did not come back")

    # app lifecycle -----------------------------------------------------
    def ha_app(self, action: str) -> None:
        self.runtime(f"/rapi/apps/homeassistant/{action}", method="POST", timeout=300)

    def ha_down(self) -> None:
        log("stopping Home Assistant")
        self.ha_app("down")
        time.sleep(3)

    def ha_up(self) -> None:
        log("starting Home Assistant")
        self.ha_app("up")
        self.wait_ready()
        log("Home Assistant is up")


def upload_tree(stack: Stack, local: pathlib.Path, remote: str,
                skip=("__pycache__",)) -> int:
    """Push a folder file by file through the runtime API."""
    count = 0
    for path in sorted(local.rglob("*")):
        if path.is_dir() or any(part in skip for part in path.parts):
            continue
        if path.suffix in (".pyc",):
            continue
        stack.write_file(f"{remote}/{path.relative_to(local)}", path.read_bytes())
        count += 1
    return count


def config_flow(stack: Stack, handler: str, name: str) -> str | None:
    """Create a config entry through its flow's first (name-only) step."""
    flow = stack.ha("/api/config/config_entries/flow", {"handler": handler})
    flow_id = flow.get("flow_id")
    if not flow_id:
        log(f"{handler}: could not start a flow: {flow}")
        return None
    out = stack.ha(f"/api/config/config_entries/flow/{flow_id}",
                   {"system_name": name})
    return (out.get("result") or {}).get("entry_id")


def entries(stack: Stack) -> list[dict]:
    raw = stack.read_file(f"{HA_DIR}/.storage/core.config_entries")
    return json.loads(raw)["data"]["entries"] if raw else []


def entry_of(stack: Stack, domain: str) -> dict | None:
    for entry in entries(stack):
        if entry["domain"] == domain:
            return entry
    return None


# --- steps -------------------------------------------------------------------


def step_scenario(stack: Stack, scenario: pathlib.Path) -> None:
    log(f"loading scenario {scenario.name}")
    req = urllib.request.Request(
        stack.base + "/api/scenario?save=1&run=1",
        data=scenario.read_bytes(),
        method="POST",
        headers={"Content-Type": "text/yaml"},
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        out = json.loads(resp.read().decode())
    log(f"scenario {out['name']} running={out['running']} "
        f"saved={out['saved']} components={len(out['components'])}")

    status = stack.exec_in(
        "mosquitto",
        "mosquitto_sub -t thermobench/heatpumpsn_house/status -C 1 -W 4",
        timeout=60,
    )
    if "online" in (status.get("stdout") or ""):
        log("simulator MQTT bridge is publishing")
        return
    log("no MQTT status topic: restarting the simulator app after the broker")
    stack.runtime("/rapi/apps/simulator/down", method="POST", timeout=200)
    time.sleep(2)
    stack.runtime("/rapi/apps/simulator/up", method="POST", timeout=300)
    time.sleep(8)
    step_scenario(stack, scenario)


def step_wire(stack: Stack) -> None:
    out = stack.runtime("/rapi/ha/scripts/wire", {}, timeout=280)
    log(f"wire: {json.dumps(out.get('steps', {}))[:200]}")


def step_component(stack: Stack) -> None:
    source = REPO / "custom_components" / "multi2zone_heating"
    count = upload_tree(stack, source, f"{HA_DIR}/custom_components/multi2zone_heating")
    log(f"integration: {count} files uploaded")


def step_vtherm(stack: Stack) -> None:
    marker = f"{HA_DIR}/custom_components/versatile_thermostat/manifest.json"
    if stack.read_file(marker):
        log(f"VTherm already installed ({VTHERM_VERSION} expected)")
        return
    log(f"downloading Versatile Thermostat {VTHERM_VERSION}")
    with urllib.request.urlopen(VTHERM_ZIP, timeout=180) as resp:
        blob = resp.read()
    target = pathlib.Path("/tmp/vtherm.zip")
    target.write_bytes(blob)
    count = 0
    with zipfile.ZipFile(target) as archive:
        for name in archive.namelist():
            if name.endswith("/"):
                continue
            stack.write_file(
                f"{HA_DIR}/custom_components/versatile_thermostat/{name}",
                archive.read(name),
            )
            count += 1
    log(f"VTherm: {count} files uploaded")


def step_restart(stack: Stack) -> None:
    stack.ha_down()
    stack.ha_up()


def step_entry(stack: Stack) -> None:
    entry = entry_of(stack, "multi2zone_heating")
    if entry:
        log(f"config entry already there: {entry['entry_id']}")
        return
    entry_id = config_flow(stack, "multi2zone_heating", "House")
    if not entry_id:
        raise SystemExit("could not create the multi2zone_heating entry")
    log(f"created config entry {entry_id}")
    time.sleep(8)


def step_options(stack: Stack, options: dict) -> None:
    # Lovelace and entry options are flushed from memory on shutdown, so the
    # entry has to be written with HA down.
    stack.ha_down()
    raw = stack.read_file(f"{HA_DIR}/.storage/core.config_entries")
    if not raw:
        raise SystemExit("no config entry storage found")
    store = json.loads(raw)
    patched = False
    for entry in store["data"]["entries"]:
        if entry["domain"] != "multi2zone_heating":
            continue
        entry["options"] = options
        entry["modified_at"] = time.strftime("%Y-%m-%dT%H:%M:%S+00:00",
                                             time.gmtime())
        patched = True
        log(f"options written for {entry['entry_id']}")
    if not patched:
        raise SystemExit("no multi2zone_heating entry to patch")
    stack.write_file(f"{HA_DIR}/.storage/core.config_entries",
                     json.dumps(store, indent=2).encode())

    # the screenshot service lives on the stack network and logs in as the owner
    config = stack.read_file(f"{HA_DIR}/configuration.yaml") or b""
    text = config.decode()
    if "trusted_networks" not in text:
        text = text.rstrip("\n") + """

# Testbed only: the screenshot service (and anything else on the stack network)
# logs in as the owner, so a page can be rendered without a login form.
homeassistant:
  auth_providers:
    - type: trusted_networks
      trusted_networks:
        - 172.16.0.0/12
      allow_bypass_login: true
    - type: homeassistant
"""
        stack.write_file(f"{HA_DIR}/configuration.yaml", text.encode())
        log("configuration.yaml: trusted_networks added")
    stack.ha_up()


def resource_url(dashboard: dict, bundle: pathlib.Path) -> str:
    """The resource URL, with a cache buster that follows the bundle contents.

    Home Assistant hands /local out with a 31 day cache, so a rebuilt bundle is
    invisible in the browser until its URL changes.  Deriving the query from the
    bundle hash means a reinstall always lands, without a version to bump.
    """
    digest = hashlib.sha256(bundle.read_bytes()).hexdigest()[:8]
    base = dashboard["resource"].split("?", 1)[0]
    return f"{base}?v={digest}"


def step_card(stack: Stack, bundle: pathlib.Path, dashboard: dict) -> None:
    stack.ha_down()
    stack.write_file(f"{HA_DIR}/www/multi2zone-heating-card.js", bundle.read_bytes())
    log(f"card bundle: {bundle.name} ({bundle.stat().st_size} bytes)")
    url = resource_url(dashboard, bundle)

    path = f"{HA_DIR}/.storage/lovelace_resources"
    store = json.loads(stack.read_file(path) or b"null") or {
        "version": 1, "minor_version": 1, "key": "lovelace_resources",
        "data": {"items": []},
    }
    items = store["data"].setdefault("items", [])
    for item in items:
        if item.get("url", "").startswith("/local/multi2zone-heating-card.js"):
            item["url"] = url
            break
    else:
        items.append({"id": "multi2zoneheatingcard00000000000001",
                      "url": url, "type": "module"})
    stack.write_file(path, json.dumps(store, indent=2).encode())

    path = f"{HA_DIR}/.storage/lovelace_dashboards"
    store = json.loads(stack.read_file(path) or b"null") or {
        "version": 1, "minor_version": 1, "key": "lovelace_dashboards",
        "data": {"items": []},
    }
    items = store["data"].setdefault("items", [])
    meta = {"mode": "storage", "show_in_sidebar": True, "require_admin": False,
            **dashboard["dashboard"]}
    for index, item in enumerate(items):
        if item.get("url_path") == meta["url_path"]:
            items[index] = meta
            break
    else:
        items.append(meta)
    stack.write_file(path, json.dumps(store, indent=2).encode())

    path = f"{HA_DIR}/.storage/lovelace.multi2zone"
    store = {
        "version": 1,
        "minor_version": 1,
        "key": "lovelace.multi2zone",
        "data": {
            "config": {
                "title": dashboard["dashboard"]["title"],
                "views": dashboard["views"],
            }
        },
    }
    stack.write_file(path, json.dumps(store, indent=2).encode())
    log("lovelace: resource, dashboard and views written")
    stack.ha_up()


def climate_for(states: dict[str, dict], name: str) -> str | None:
    """The room's thermostat — never the simulator's own climate entity."""
    slug = name.lower().replace(" ", "_")
    return next((eid for eid in states
                 if eid.startswith("climate.")
                 and "thermobench_" not in eid
                 and slug in eid), None)


def step_thermostats(stack: Stack, options: dict) -> None:
    """One VTherm over_switch per room, driving the room's heat-request switch."""
    states = stack.states()
    wanted = []
    for room in options["rooms"]:
        name = room["name"]
        slug = name.lower().replace(" ", "_")
        switch = next((eid for eid in states
                       if eid.startswith("switch.") and eid.endswith("_heat_request")
                       and slug in eid), None)
        sensor = f"sensor.thermobench_heatpumpsn_house_{slug}_temperature"
        if not switch:
            raise SystemExit(f"no heat-request switch found for {name}")
        wanted.append((name, switch, sensor))

    existing = [e for e in entries(stack) if e["domain"] == "versatile_thermostat"]
    if len(existing) >= len(wanted):
        log(f"VTherm: {len(existing)} entries already exist")
    else:
        outside = "sensor.thermobench_heatpumpsn_house_outside_temperature"
        for name, switch, sensor in wanted:
            create_vtherm(stack, name, switch, sensor, outside)
        time.sleep(5)

    # A thermostat that is off asks for nothing: put the demo in a heating state.
    targets = {"Living": 22.0, "Kitchen": 22.0, "Bedroom": 23.0}
    states = stack.states()
    for name, _switch, _sensor in wanted:
        climate = climate_for(states, name)
        if not climate:
            log(f"{name}: no thermostat entity yet")
            continue
        stack.ha("/api/services/climate/set_hvac_mode",
                 {"entity_id": climate, "hvac_mode": "heat"})
        stack.ha("/api/services/climate/set_temperature",
                 {"entity_id": climate, "temperature": targets.get(name, 21.0)})
        log(f"{name}: {climate} -> heat {targets.get(name, 21.0)} °C")


def create_vtherm(stack: Stack, name: str, switch: str, sensor: str,
                  outside: str) -> None:
    """Walk VTherm's config flow: type, then every form with defaults+overrides."""
    overrides = {
        "name": name,
        "underlying_switch_1": switch,
        "underlying_entity_ids": [switch],
        "heater_entity_id": switch,
        "temperature_sensor_entity_id": sensor,
        "external_temperature_sensor_entity_id": outside,
        "use_presets_central_config": False,
        "use_tpi_central_config": False,
        "use_advanced_central_config": False,
        "use_main_central_config": False,
        "use_central_mode": False,
        "used_by_controls_central_boiler": False,
        "cycle_min": 1,
        "safety_delay_min": 60,
        "safety_min_on_percent": 0.5,
        "safety_default_on_percent": 0.0,
        "tpi_coef_int": 0.6,
        "tpi_coef_ext": 0.01,
        "temp_min": 7,
        "temp_max": 30,
        "step_temperature": 0.1,
    }
    flow = stack.ha("/api/config/config_entries/flow",
                    {"handler": "versatile_thermostat"})
    flow_id = flow.get("flow_id")
    if not flow_id:
        raise SystemExit(f"VTherm: could not start a flow for {name}")
    step = stack.ha(f"/api/config/config_entries/flow/{flow_id}",
                    {"thermostat_type": "thermostat_over_switch"})
    visited: set[str] = set()
    for _ in range(16):
        kind = step.get("type")
        if kind == "create_entry":
            log(f"VTherm {name}: {(step.get('result') or {}).get('entry_id')}")
            return
        if kind == "menu":
            schema = step.get("data_schema") or []
            options = schema[0].get("options", []) if schema else []
            options = [opt[0] if isinstance(opt, (list, tuple)) else opt
                       for opt in options]
            choice = next(
                (c for c in ("main", "type", "tpi", "advanced", "presets", "finalize")
                 if c in options and c not in visited),
                None,
            )
            if choice is None:
                raise SystemExit(f"VTherm {name}: stuck at menu {options}")
            visited.add(choice)
            step = stack.ha(f"/api/config/config_entries/flow/{flow_id}",
                            {"next_step_id": choice})
            continue
        if kind == "form":
            payload = {}
            for item in step.get("data_schema") or []:
                field = item.get("name")
                if field in overrides:
                    payload[field] = overrides[field]
                elif item.get("required") and item.get("default") is not None:
                    payload[field] = item["default"]
            if "name" in {i.get("name") for i in step.get("data_schema") or []}:
                payload.setdefault("name", name)
            step = stack.ha(f"/api/config/config_entries/flow/{flow_id}", payload)
            if step.get("errors"):
                raise SystemExit(f"VTherm {name}: {step['errors']}")
            continue
        raise SystemExit(f"VTherm {name}: unexpected step {kind}")
    raise SystemExit(f"VTherm {name}: flow did not finish")


def step_automations(stack: Stack, options: dict) -> None:
    """The component has no VTherm hook: the inhibition switch reaches it here."""
    states = stack.states()
    for room in options["rooms"]:
        name = room["name"]
        slug = name.lower().replace(" ", "_")
        climate = climate_for(states, name)
        inhibit = next((eid for eid in states
                        if eid.startswith("switch.") and eid.endswith("_inhibition")
                        and slug in eid), None)
        if not climate or not inhibit:
            log(f"{name}: no climate/inhibition entity, skipping the automation")
            continue
        body = {
            "alias": f"{name}: inhibit the thermostat with the zone",
            "description": (
                "multi2zone has no VTherm inhibition input, so the room's "
                "inhibition switch turns the thermostat off."
            ),
            "trigger": [{"platform": "state", "entity_id": inhibit}],
            "action": [
                {
                    "service": "climate.set_hvac_mode",
                    "target": {"entity_id": climate},
                    "data": {
                        "hvac_mode": (
                            "{{ 'off' if trigger.to_state.state == 'on' else 'heat' }}"
                        )
                    },
                }
            ],
            "mode": "single",
        }
        automation_id = f"mz_inhibit_{slug}"
        stack.ha(f"/api/config/automation/config/{automation_id}", body,
                 method="POST")
        log(f"automation {automation_id}: {inhibit} -> {climate}")


def step_verify(stack: Stack) -> None:
    states = stack.states()
    patterns = [
        "sensor.house_state",
        "sensor.house_boiler_state",
        "switch.living_heat_request",
        "switch.living_heating_enabled",
        "switch.living_inhibition",
        "climate.living",
        "climate.kitchen",
        "climate.bedroom",
        "binary_sensor.heatpumpsn_controller_pump_1_running",
        "sensor.thermobench_heatpumpsn_house_pump1_flow_temp",
        "sensor.thermobench_heatpumpsn_house_pump1_return_temp",
        "sensor.thermobench_heatpumpsn_house_outside_temperature",
    ]
    for entity_id in patterns:
        state = states.get(entity_id)
        log(f"{entity_id} = {state['state'] if state else 'MISSING'}")
    unavailable = [eid for eid, st in states.items()
                   if st["state"] == "unavailable" and "thermobench" in eid]
    log(f"unavailable simulator entities: {len(unavailable)}")


# --- entry point -------------------------------------------------------------


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default=BASE)
    parser.add_argument("--scenario", default=str(
        REPO.parent / "ThermoBench" / "scenarios" / "heatpumpsn_house.yaml"))
    parser.add_argument("--card-bundle", default=str(
        REPO.parent / "multi2zone-heating-card" / "dist" / "multi2zone-heating-card.js"))
    parser.add_argument("--from", dest="start", default=STEPS[0], choices=STEPS)
    parser.add_argument("--only", default=None, choices=STEPS)
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args()

    if args.list:
        print("\n".join(STEPS))
        return 0

    stack = Stack(args.base)
    options = json.loads((HERE / "entry.json").read_text())
    options.pop("_comment", None)
    dashboard = json.loads((HERE / "dashboard.json").read_text())
    scenario = pathlib.Path(args.scenario)
    bundle = pathlib.Path(args.card_bundle)

    selected = STEPS[STEPS.index(args.only):STEPS.index(args.only) + 1] \
        if args.only else STEPS[STEPS.index(args.start):]

    for step in selected:
        log(f"--- {step}")
        if step == "scenario":
            step_scenario(stack, scenario)
        elif step == "wire":
            step_wire(stack)
        elif step == "component":
            step_component(stack)
        elif step == "vtherm":
            step_vtherm(stack)
        elif step == "restart":
            step_restart(stack)
        elif step == "entry":
            step_entry(stack)
        elif step == "options":
            step_options(stack, options)
        elif step == "card":
            step_card(stack, bundle, dashboard)
        elif step == "thermostats":
            step_thermostats(stack, options)
        elif step == "automations":
            step_automations(stack, options)
        elif step == "verify":
            step_verify(stack)
    log("done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
