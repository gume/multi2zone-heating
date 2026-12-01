# Example installation — two radiator circuits, one mixed floor circuit, DHW priority

A worked configuration for a three-storey house: a gas condensing boiler with a
DHW buffer, a HeatpumpsN controller on an ESP32 that owns the pumps and the
boiler heat call, EMS-ESP on the Buderus/Bosch EMS bus, two unmixed radiator
circuits (MF and TF) and one mixed floor circuit (BF).

Every id below was read from the live installation. Nothing is a placeholder.

## 1. How the roles map

| Plant | Role here | Why |
|---|---|---|
| Boiler heat call (`binary_sensor.heatpumpsn_controller_heater`) | `BoilerMode.EXTERNAL`, observed | The controller owns it; the burner must never be commanded from Home Assistant |
| Pump MF, Pump TF, Pump BF | Managed circuits | Home Assistant writes the per-circuit demand, the controller drives the pump |
| 3-way mixer, floor setpoint | Not touched | Blending is the controller's loop, not ours |
| DHW charging | `ready_entity_id` boundary | The boiler cannot heat the circuits while charging |
| Pump power meters | Display only | Hydraulic coupling makes power ambiguous; state is the truth |
| Room thermostats | VTherm over the room's heat-request switch | The switch is what VTherm operates as its heater |

Two decisions worth stating, because they invert earlier testbed advice:

- **The floor circuit is `managed`, not `external`.** Rooms may only belong to
  managed circuits, and in this house Home Assistant does raise the floor
  demand. In the ThermoBench scenario the floor loop is read-only because the
  simulator's stub drives it; that is a property of the testbed, not of this
  house.
- **The mixer stays the controller's.** It is displayed on the card, never
  written by the integration.

## 2. Retire the keep-alive automations first

The installation runs these:

```
automation.heatpumpsn_heating_keep_alive
automation.heatpumpsn_heating_keep_alive_mf
automation.heatpumpsn_heating_keep_alive_tf
```

They were the only thing keeping the loops armed before this integration. Once
the integration manages MF and TF, **both publishers write the same switch**: the
integration turns a loop off when its rooms stop asking, and the automation
republishes `ON` a moment later. Disable all three before switching a circuit to
managed, or the circuit will never stay off and parity will report a permanent
disagreement.

The integration's own keep-alive covers the same job: `keep_alive_enabled`,
interval 60 s, targets `circuits` — well inside the controller's 600 s window.

## 3. Circuit wiring

All three circuits use the controller's loop switch as the demand, the pump
state as feedback, and `overrun_mode: external`: the controller keeps a pump
running for 300 s after its demand ends, which is not a parity fault. Set
`external_overrun_timeout` above that (400 s).

| Circuit | id | switch | feedback | power (display) |
|---|---|---|---|---|
| Middle floor | `mf` | `switch.heatpumpsn_controller_heating_loop_1` | `binary_sensor.heatpumpsn_controller_pump_1` | `sensor.heatpumpsn_controller_pump_1_power` |
| Top floor | `tf` | `switch.heatpumpsn_controller_heating_loop_2` | `binary_sensor.heatpumpsn_controller_pump_2` | `sensor.heatpumpsn_controller_pump_2_power` |
| Bottom floor | `bf` | `switch.heatpumpsn_controller_floor_heating` | `binary_sensor.heatpumpsn_controller_floor_pump` | `sensor.heatpumpsn_controller_floor_pump_power` |

Per circuit: `overrun_mode: external`, `external_overrun_timeout: 400`,
`preheat_seconds: 10`, no gates in this release.

Forward and return temperatures are the EMS-ESP probes on the pipe pairs — the
card reads them, the integration does not:

| Circuit | forward | return |
|---|---|---|
| MF | `sensor.temperaturesensor_28_ff64_1e93_aa77` | `sensor.temperaturesensor_28_ff64_1e9f_cf23` |
| TF | `sensor.temperaturesensor_28_ff64_1e9d_dfff` | `sensor.temperaturesensor_28_ff64_1e93_a6e3` |
| BF | `sensor.temperaturesensor_28_ff64_1e9f_9836` | `sensor.temperaturesensor_28_ff64_1e93_be20` |

## 4. Boiler and DHW

```
mode: external
switch_entity_id:   binary_sensor.heatpumpsn_controller_heater
feedback_entity_id: binary_sensor.heatpumpsn_controller_heater
fault_entity_id:    binary_sensor.heatpumpsn_fault        # template, below
ready_entity_id:    binary_sensor.heating_ready           # template, below
min_on_seconds: 300
min_off_seconds: 180
off_delay_seconds: 60
response_timeout_seconds: 120
```

Both templates have to exist before you point the configuration at them. Until
then leave the fields empty: since 0.2.2 an entity that does not exist is logged
once and ignored, but an entity that exists and reads `unknown` still makes the
boiler unavailable.

`ready_entity_id` is the important one. It is positive logic: ready when the
entity is **on**. While DHW charges, the circuits receive no heat, and without
this boundary every charge cycle would look like a delivery failure:
`delivery_timeout` (300 s) would expire, rooms would latch `NO_DELIVERY` and
inhibit their thermostats. With the boundary set, rooms report `BOILER_FAULT`
inhibition instead, which is what is happening.

Your DHW flags are `binary_sensor.boiler_wwcharging` and
`binary_sensor.boiler_wwrecharging`; treat either as "not ready":

```yaml
template:
  - binary_sensor:
      - name: Heating ready
        unique_id: hpn_heating_ready
        state: >-
          {{ not is_state('binary_sensor.boiler_wwcharging', 'on')
             and not is_state('binary_sensor.boiler_wwrecharging', 'on') }}
      - name: HeatpumpsN fault
        unique_id: hpn_fault
        state: >-
          {{ states('sensor.heatpumpsn_controller_system_error_code') | int(0) != 0 }}
```

## 5. Rooms

Eight heating thermostats, one per zone. The room's `heat_request` switch is
created by the integration and is what VTherm must operate as its heater; point
the room's request source at the VTherm entity so demand survives a restart with
the thermostat's own intent rather than the integration's memory (see ADR 0001).

| Floor | Room id | Name | Request source | Temperature |
|---|---|---|---|---|
| BF | `bf_floor` | Bottom floor | `climate.thermostat_floor` | `sensor.temperature_humidity_sensor_d281_temperature` (Lab) |
| MF | `mf_bath` | Bathroom MF | `climate.thermostat_bathroom_mf_radiator` | `sensor.temperature_humidity_sensor_169d_temperature` |
| MF | `mf_kitchen` | Kitchen | `climate.thermostat_kitchen_radiator` | `sensor.temperature_humidity_sensor_adcb_temperature` |
| MF | `mf_marcell` | Marcell's room | `climate.thermostat_marcell_radiator` | `sensor.temperature_humidity_sensor_a6ce_temperature` |
| MF | `mf_sport` | Sport room | `climate.thermostat_sport_radiator` | `sensor.temperature_humidity_sensor_6596_temperature` |
| TF | `tf_bath` | Bathroom TF | `climate.thermostat_bathroom_tf_radiator` | `sensor.temperature_humidity_sensor_9afa_temperature` |
| TF | `tf_david` | David's room | `climate.thermostat_david_radiator` | `sensor.temperature_humidity_sensor_2a38_temperature` |
| TF | `tf_aa` | AA room | `climate.thermostat_aa_radiator` | `sensor.temperature_humidity_sensor_a3ec_temperature` |

Per room: `request_entity_id: climate.<as above>`, `request_kind: climate`,
`delivery_timeout: 300`, `enabled_by_default: true`, `inhibit_backend: switch`.

### The bottom floor is one zone, not five rooms

It has one thermostat for the circuit and five temperature probes:

| Where | Sensor |
|---|---|
| Lab | `sensor.temperature_humidity_sensor_d281_temperature` |
| Bathroom BF | `sensor.bth01_1223_temperature` |
| Boiler room | `sensor.bth01_f4fe_temperature` |
| Garage | `sensor.bth01_6f31_temperature` |
| Entrance hall | `sensor.0xa4c138140a7fedfa_temperature` |
| Dining room | `sensor.temperature_humidity_sensor_e9ad_temperature` |

Multi2Zone needs one request source per zone, so the zone is `bf_floor` and the
probes are card facts. If you later put a thermostat on the lab or the garage,
that becomes its own room and its own demand.

The **dining room** is the exception that belongs on the diagram rather than in
a bubble: it has floor heating only and no thermostat, so it draws as its own
room card through the circuit's `rooms` list, with a temperature and no demand
of its own. That is what `circuits.bf.rooms` is for — a room that is part of the
plant but not part of the system.

### More climates than zones

There are more `climate.*` entities than real rooms: AC units, per-device
thermostats, and a router proxy that presents AC and radiator as one room
climate. None of that changes the heating model.

Multi2Zone cares about exactly one class of climate entity: the heating
thermostat that drives the room's `heat_request` switch — the `*_radiator` and
`floor` entities in the table above. Cooling is not part of this integration at
all, and the AC keeps running on its own thermostat and router.

What follows from that:

- **One room entry per heating thermostat, never per climate entity.** A second
  entry for the same zone (the AC, or the router) would double the demand and
  make the zone look twice as large.
- **The AC and router climates stay out of the room list.** They are harmless as
  long as they are not a `request_entity_id`. If you want to see what the AC is
  doing, add it to the room as a card fact:

  ```yaml
  mf_marcell:
    name: Marcell
    climate: climate.thermostat_marcell_radiator
    entities:
      - climate.thermostat_marcell_ac
  ```

### One path per room, not two

The heat-request switch and the request entity are two directions of the same
link, and **one direction is enough**:

| | multi2zone reads | the thermostat drives | use when |
|---|---|---|---|
| **A** | `climate.<room>_radiator` | whatever it already drives | the thermostat publishes `power_percent` or `hvac_action` — the normal case |
| **B** | its own `switch.<room>_heat_request` | that switch | the thermostat is a plain switch thermostat with no percentage, or you want the switch to be the single source |

In A the heat-request switch is written by VTherm and read by nobody, so it is
only a visible actuator. In B the climate is not consulted at all. Configuring
both is not a cross and does no harm — A wins, because a room with a request
entity never looks at its switch — but it is redundant, and it is exactly what
makes this look like a loop.

The switch check belongs to **B**: if you wire VTherm to
`switch.<room>_heat_request`, watch that switch once while the room calls for
heat. If it does not follow the thermostat, the room asks, the thermostat is
satisfied, and the circuit never sees the demand.

Prefer A: the switch's memory is volatile, so after a restart it starts `off`
until VTherm re-asserts it, while VTherm's own intent survives and is what
multi2zone reads in A (see ADR 0001).

In A the switch reports `used_as_request_source: false` and names the
`request_source` entity, so a room can be heating while its switch reads off.
That is not a fault: the room's `Demand`, `Heating active` and `State` sensors
are the truth.

The attic (`sensor.temperature_humidity_sensor_50da_temperature`) is unheated:
leave it out of the system, or add it to the card only as a room with a
`temperature` and no `climate`.

## 6. Timings

```
demand_debounce: 30
demand_hold: 120
command_timeout: 30
retry_count: 3
recovery_time: 60
no_delivery_retry: 600
reconcile_interval: 30
gate_command_timeout: 5
```

`command_timeout × retry_count = 90 s` stays well inside the controller's 600 s
demand keep-alive, so the integration always complains before the plant gives
up (see [`SAFETY.md`](SAFETY.md) §5).

## 7. Card configuration

```yaml
type: custom:multi2zone-heating-diagram
title: Heating system
entity_prefix: heatpumpsn_controller_
heat_source:
  name: Gas boiler
  entities:
    - sensor.boiler_curflowtemp
    - sensor.heatpumpsn_controller_boiler_supply_temperature
    - sensor.boiler_curburnpow
    - sensor.boiler_burnstarts
    - binary_sensor.heatpumpsn_controller_heater
    - binary_sensor.boiler_wwcharging
    - sensor.heatpumpsn_controller_system_error_text
outdoor:
  - sensor.owm_korona_temperature
  - sensor.owm_korona_humidity
circuits:
  mf:
    pump: binary_sensor.heatpumpsn_controller_pump_1
    switch: switch.heatpumpsn_controller_heating_loop_1
    flow_temp: sensor.temperaturesensor_28_ff64_1e93_aa77
    return_temp: sensor.temperaturesensor_28_ff64_1e9f_cf23
    entities:
      - sensor.heatpumpsn_controller_pump_1_power
  tf:
    pump: binary_sensor.heatpumpsn_controller_pump_2
    switch: switch.heatpumpsn_controller_heating_loop_2
    flow_temp: sensor.temperaturesensor_28_ff64_1e9d_dfff
    return_temp: sensor.temperaturesensor_28_ff64_1e93_a6e3
    entities:
      - sensor.heatpumpsn_controller_pump_2_power
  bf:
    pump: binary_sensor.heatpumpsn_controller_floor_pump
    switch: switch.heatpumpsn_controller_floor_heating
    flow_temp: sensor.temperaturesensor_28_ff64_1e9f_9836
    return_temp: sensor.temperaturesensor_28_ff64_1e93_be20
    rooms:
      - bf_dining
    mixer:
      position: sensor.heatpumpsn_controller_mixer_position
      temperature: sensor.heatpumpsn_controller_mixer_forward_temperature
    entities:
      - sensor.heatpumpsn_controller_floor_pump_power
      - sensor.heatpumpsn_controller_floor_return_temperature
      - number.heatpumpsn_controller_floor_setpoint
      - sensor.heatpumpsn_controller_mixer_position_age
      - sensor.heatpumpsn_controller_mixer_motor_power
      - sensor.mixermeter_bmi160_mixer_value
rooms:
  bf_floor:
    name: Bottom floor
    climate: climate.thermostat_floor
    temperature: sensor.temperature_humidity_sensor_d281_temperature
    entities:
      - sensor.bth01_1223_temperature
      - sensor.bth01_f4fe_temperature
      - sensor.bth01_6f31_temperature
      - sensor.0xa4c138140a7fedfa_temperature
  bf_dining:
    name: Dining room
    temperature: sensor.temperature_humidity_sensor_e9ad_temperature
    emitter_label: Floor
  mf_bath:
    name: Bathroom MF
    climate: climate.thermostat_bathroom_mf_radiator
    temperature: sensor.temperature_humidity_sensor_169d_temperature
  mf_kitchen:
    name: Kitchen
    climate: climate.thermostat_kitchen_radiator
    temperature: sensor.temperature_humidity_sensor_adcb_temperature
  mf_marcell:
    name: Marcell
    climate: climate.thermostat_marcell_radiator
    temperature: sensor.temperature_humidity_sensor_a6ce_temperature
    entities:
      - climate.thermostat_marcell_ac
  mf_sport:
    name: Sport room
    climate: climate.thermostat_sport_radiator
    temperature: sensor.temperature_humidity_sensor_6596_temperature
    entities:
      - climate.thermostat_sport_ac
  tf_bath:
    name: Bathroom TF
    climate: climate.thermostat_bathroom_tf_radiator
    temperature: sensor.temperature_humidity_sensor_9afa_temperature
  tf_david:
    name: David
    climate: climate.thermostat_david_radiator
    temperature: sensor.temperature_humidity_sensor_2a38_temperature
    entities:
      - climate.thermostat_david_ac
  tf_aa:
    name: AA room
    climate: climate.thermostat_aa_radiator
    temperature: sensor.temperature_humidity_sensor_a3ec_temperature
    entities:
      - climate.thermostat_aa_ac
```

Notes on your entities:

- the mixer's `target` key expects a target **position** (a fraction or a
  percentage), which your controller does not publish. The floor setpoint is a
  target *temperature* in `number.heatpumpsn_controller_floor_setpoint`, so it
  rides along as a fact in the BF bubble instead of being misread as a position;
- `entity_prefix` only strips the prefix from bubble titles, it does not change
  which entity is read;
- `mixer_position_age` and the independent `mixermeter_bmi160_mixer_value` both
  sit in the BF bubble, so a hung encoder is visible next to the controller's
  own dead-reckoned position.

## 8. What this integration does not do here

- No mixer control and no floor setpoint — the controller owns both.
- No DHW modelling. The ready sensor is the whole boundary; the integration does
  not schedule, prioritise or wait for a charge to finish.
- No room temperature inputs. Room readings come from the card configuration
  only; the integration never reads a room thermometer.
- No use of pump power. Power is a display fact; the pump state entities are the
  feedback, because three pumps on one manifold make power ambiguous.
- No staging, no weather compensation, no modulation, no cooling.

## 9. Watch-outs specific to this house

- **Two owners for one switch.** See §2: disable the keep-alive automations for
  any circuit the integration manages.
- **Two alarm systems.** `binary_sensor.heatpumpsn_observer_heating_problem` and
  `sensor.heatpumpsn_observer_heating_alerts` watch the plant independently of
  this integration's parity sensors. Decide which one pages you; the observer
  knows the plant, the integration knows the demand.
- **Three pumps on a common manifold**: power per pump drops when others run.
  Never use a power threshold as proof that a pump is running.
- **The BMI160 encoder can hang** (`sensor.mixermeter_bmi160_status`,
  `binary_sensor.heatpumpsn_controller_mixer_endstop_home_pending`). The card
  puts the independent reading beside the controller's position so a stuck
  encoder is visible rather than silent.
- **DHW priority** suspends the circuits for the length of a charge. With the
  ready sensor wired, that reads as inhibition; without it, as failure.
- **Boiler short-cycling** is tracked by `sensor.boiler_burnstarts`. The
  integration enforces `min_on`/`min_off` and the controller its own 180 s
  anti-cycle, so a rising start count is the thing to watch, not the individual
  cycle.
- **Controller keep-alive is 600 s.** Restarting Home Assistant while heating is
  harmless; leaving it down longer stops the circuits by design.
