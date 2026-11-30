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

## Status

Blocked on the simulator description and token access.  No Docker in the
current shell, so the E2E lab cannot start here yet.
