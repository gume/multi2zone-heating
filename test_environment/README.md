# Test environment

The base simulator is a separate project.  This folder documents the adapter
contract and holds the Home Assistant demo-scene configuration once the
simulator interface is available.

See [`SIMULATOR_REQUIREMENTS.md`](SIMULATOR_REQUIREMENTS.md) for the requested
simulator and demo-scene features.

## Adapter contract (draft)

The adapter must expose, or map to Home Assistant:

| Need | Shape |
|---|---|
| Room temperature | `sensor.<room>_temperature` |
| Room target | `number.<room>_target` or a climate entity |
| Room request | climate/switch/binary sensor/valve |
| Gate state | switch/valve |
| Circuit state | switch/binary sensor |
| Boiler state | switch/binary sensor |
| Outdoor temperature | `sensor.outdoor_temperature` |
| Fault injection | switches or services |
| Time scale | `number.sim_time_scale` |
| Advance / reset | services or buttons |
| Discovery | manifest or documented entity naming |

## Demo scene

Planned: 3 circuits, 5–6 rooms, one managed boiler, one external circuit, mixed
managed gates, realistic outdoor profile and accelerated time.

## In-process fake plant

`fake_plant.py` implements the observable part of the contract without the
external simulator: room temperatures, requests, actuators, gates and feedback
contacts.  It is used by `tests/test_closed_loop.py` to drive the real
coordinator through Home Assistant service calls and back into the plant.

For a quick look at the engine without Home Assistant:

```bash
python3 scripts/simulate.py --rooms 3 --steps 12
```

The script prints temperature, demand and boiler state for each simulated step.

## Status

The external simulator is still blocked on its description and token access.
The in-process fake plant lets the demand/actuator loop be tested now; the HTTP
adapter will be added when the simulator API is known.  No Docker in the current
shell, so the remote E2E lab cannot start here yet.
