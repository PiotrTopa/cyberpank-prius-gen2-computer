"""
Application State - Single Source of Truth.

This module defines the complete application state structure.
All state is immutable - changes create new state objects.
"""

from dataclasses import dataclass, field, replace
from typing import Dict, FrozenSet, Mapping, Optional
from enum import Enum, auto


class AudioSource(Enum):
    """Audio source types."""
    UNKNOWN = auto()
    AM = auto()
    FM = auto()
    CD = auto()
    AUX = auto()
    BLUETOOTH = auto()
    USB = auto()


class ClimateMode(Enum):
    """Climate control mode."""
    OFF = auto()
    AUTO = auto()
    MANUAL = auto()
    DEFROST = auto()


class GearPosition(Enum):
    """Gear/shift position."""
    PARK = auto()
    REVERSE = auto()
    NEUTRAL = auto()
    DRIVE = auto()
    B = auto()  # Engine braking mode


class FuelType(Enum):
    """Active fuel type."""
    OFF = auto()
    PETROL = auto()
    LPG = auto()


@dataclass(frozen=True)
class AudioState:
    """
    Audio system state.
    
    UI/state values only (no AVC-LAN audio path, see io/egress.py):
    - Volume: 0-63 (6-bit)
    - Bass/Mid/Treble: -5 to +5
    - Balance/Fader: -7 to +7
    """
    volume: int = 25
    muted: bool = False
    bass: int = 0
    mid: int = 0
    treble: int = 0
    balance: int = 0  # Negative = Left, Positive = Right
    fader: int = 0    # Negative = Rear, Positive = Front
    source: AudioSource = AudioSource.UNKNOWN
    
    def with_volume(self, volume: int) -> "AudioState":
        """Return new state with updated volume."""
        return replace(self, volume=max(0, min(63, volume)))
    
    def with_bass(self, bass: int) -> "AudioState":
        """Return new state with updated bass."""
        return replace(self, bass=max(-5, min(5, bass)))
    
    def with_mid(self, mid: int) -> "AudioState":
        """Return new state with updated mid."""
        return replace(self, mid=max(-5, min(5, mid)))
    
    def with_treble(self, treble: int) -> "AudioState":
        """Return new state with updated treble."""
        return replace(self, treble=max(-5, min(5, treble)))
    
    def with_balance(self, balance: int) -> "AudioState":
        """Return new state with updated balance."""
        return replace(self, balance=max(-7, min(7, balance)))
    
    def with_fader(self, fader: int) -> "AudioState":
        """Return new state with updated fader."""
        return replace(self, fader=max(-7, min(7, fader)))


@dataclass(frozen=True)
class ClimateState:
    """
    Climate control state.
    
    Based on Toyota Prius Gen 2 climate specifications:
    - Temperature: 18-28°C (0.5° steps in some modes)
    - Fan speed: 0-7 (0 = off)
    """
    target_temp: float = 22.0
    inside_temp: Optional[float] = None
    outside_temp: Optional[float] = None  # AVC-LAN only (E0 5D F7); None = no fresh value
    fan_speed: int = 0  # 0-7
    ac_on: bool = False
    auto_mode: bool = False
    recirculation: bool = False
    defrost: bool = False          # front windshield defrost (AVC F3 b1 0x10)
    mode: ClimateMode = ClimateMode.OFF
    # AVC-LAN climate status (1C6->110 00 E0 5D F3 ..., AVC_MAP.md)
    rear_defogger: bool = False    # rear window heater (F3 b1 0x08)
    fresh_air: bool = False        # F3 b1 0x40
    air_direction: Optional[str] = None  # face | face_foot | foot | windscreen_foot
    system_on: Optional[bool] = None     # False = climate OFF (fan 0); None = unknown
    status_source: Optional[str] = None  # "avc" | "bean": who delivered the climate status
    # A/C compressor (BEAN, CONFIRMED 2026-11-14): 52:ED is the A/C amp's
    # request to the HV ECU, 98:EC the gateway's feedback to the A/C amp.
    compressor_target_rpm: Optional[int] = None   # 52:ED b3-4
    compressor_rpm: Optional[int] = None          # 98:EC b0-1 (actual)
    compressor_running: Optional[bool] = None     # 52:ED b0 0x40
    ac_switch_on: Optional[bool] = None           # 52:ED b0 0x20 (A/C switch on)
    
    def with_target_temp(self, temp: float) -> "ClimateState":
        """Return new state with updated target temperature."""
        return replace(self, target_temp=max(18.0, min(28.0, temp)))
    
    def with_fan_speed(self, speed: int) -> "ClimateState":
        """Return new state with updated fan speed."""
        return replace(self, fan_speed=max(0, min(7, speed)))


@dataclass(frozen=True)
class VehicleState:
    """
    Vehicle state (power, gear, etc.).
    
    Represents the hybrid system and drive state.
    """
    ready_mode: bool = False      # READY indicator on
    acc_on: bool = False          # ACC power on (BEAN FE:83 b0 0x20)
    ig_on: bool = False           # IG-ON power on (BEAN FE:83 b0 0x40)
    # Engine turning (comm.engine_gate): rpm > 400 (BEAN FE:26 / OBD 010C),
    # else BEAN 98:27, 62:20 / CAN 0x520 presence, AVC B9; CAN 0x038 b1 alone
    # is not used (0 for 32 % of the running time at low load).
    ice_running: bool = False
    engine_running_source: Optional[str] = None  # gate source behind ice_running
    ev_mode: bool = False         # EV mode active
    gear: GearPosition = GearPosition.PARK
    # Speed. real_speed_kmh = true vehicle speed (CAN 0x0B4 / wheel speeds);
    # use it for anything physical. display_speed_kmh = what the speedometer
    # shows (BEAN FE:24, reads ~12 % above the real speed); None while BEAN
    # is silent (never derived from the real speed).
    # speed_kmh is kept for existing readers and always equals real_speed_kmh.
    real_speed_kmh: float = 0.0
    display_speed_kmh: Optional[float] = None
    speed_kmh: float = 0.0
    rpm: Optional[int] = None    # ICE RPM: BEAN FE:26, OBD 010C fallback (comm.source_priority)
    brake_switch: Optional[bool] = None  # brake pedal switch: CAN 0x230 D bit 2, BEAN FE:29 b2 0x08
    accelerator_pressed: Optional[bool] = None  # CAN 0x03A E bit 4 (P); None when stale
    moving: Optional[bool] = None        # CAN 0x0B4 E bit 0: set 7-14 km/h, clear <= 2 km/h (P)
    ice_power_request_kw: Optional[float] = None  # CAN 0x038 B x 0.23 kW (P); None when stale
    # Distance (io.dynamics_ingest). distance_total_km: since backend start,
    # from the CAN 0x230 counter (~102.8 counts/m, P) or, while it is stale,
    # the integrated true speed; distance_source "can230" / "speed".
    # odometer_km: OUR odometer (persisted, never below the meter's BEAN
    # 52:3F, which is frozen at 299,999 km on this car): base for service
    # intervals. None until the first anchor (52:3F or the persisted file).
    distance_total_km: float = 0.0
    distance_source: Optional[str] = None
    odometer_km: Optional[float] = None
    ice_stopped: Optional[bool] = None   # ICE stopped while READY (BEAN 98:27 b0 0x08)
    
    # Pedals & Fuel
    throttle_position: int = 0    # 0-100% (approx) or raw 0-255
    brake_pressed: int = 0        # 0-127 (measure of pressure)
    fuel_level: int = 30          # Petrol liters (approx 0-45) - default for testing
    # PLACEHOLDER: no input writes lpg_level (the 45 is a test default) and
    # active_fuel can only be OFF/PETROL: no input tells the backend which
    # fuel the engine burns (state.fuel_model).
    lpg_level: int = 45           # LPG liters (approx 0-60) - default for testing
    active_fuel: FuelType = FuelType.OFF  # OFF / PETROL (assumed while running)
    active_fuel_detected: bool = False    # False: PETROL is assumed, not detected

    # ── Fuel. Sources: meter_* = the combination meter's own trip computer
    # (BEAN, passively heard); everything else = our own computation from
    # CAN 0x520 x rpm (state.fuel_model). All litres are petrol-equivalent.
    fuel_basis: str = "petrol_equivalent"
    fuel_flow_rate: float = 0.0   # OURS, L/h = K x 0x520 word x rpm; 0 when ICE off

    # Instantaneous consumption as displayed: the meter's 52:90 while fresh
    # (FFFE -> our L/h, 0000 -> 0), our computed value when BEAN is stale.
    instant_consumption: float = 0.0
    consumption_unit: str = "L/h" # "L/h" or "L/100km"
    instant_consumption_source: Optional[str] = None  # "meter" / "computed"
    computed_consumption_l100km: Optional[float] = None  # OURS over true speed; None <= 5 km/h

    # Our per-drive totals (reset at IG-ON, BEAN FE:83; since start without
    # BEAN). Fuel includes standstill idling; distance = true distance.
    trip_fuel_consumed: float = 0.0  # OURS, litres this drive
    drive_distance_km: float = 0.0   # OURS, from real_speed_kmh
    drive_avg_consumption_l100km: Optional[float] = None  # OURS, None below 0.2 km

    # Combination meter's trip computer (BEAN, CONFIRMED 2026-11-14)
    meter_trip_km: Optional[float] = None            # 52:76, 0.1 km TRUE distance; not reset at IG
    meter_consumption_l100km: Optional[float] = None # 52:90 instantaneous (true speed); None when stopped/stale
    meter_consumption_stopped: Optional[bool] = None # 52:90 = FFFE (stopped, ICE running); None = stale
    meter_avg_consumption_l100km: Optional[float] = None  # 52:A2, since the meter's trip reset
    meter_trip_fuel_l: Optional[float] = None        # cross-check: 52:A2 x 52:76 / 100

    # Key-not-in-vehicle warning to the meter (BEAN 62:6E, CONFIRMED)
    key_out_warning: Optional[bool] = None    # b0 0x80
    key_out_beep: Optional[bool] = None       # b1 0x80 (the ~1.2 s beep)

    # Doors (BEAN FE:B6, CAN 0x5B6 = its gateway copy while BEAN is stale;
    # docs/BEAN_SIGNALS.md §4.1, each door checked 2026-11-17). None = unknown.
    # rear_door_open is ONE switch bit for rear-left, rear-right AND the back
    # door. back_door_open (P, io.bean_ingest): the shared bit rose within
    # 1 s of the back-door opener pulse (FE:83 b3 0x04) and has not cleared
    # since; False = the shared bit is clear or rose without the opener (a
    # rear side door). With a rear door and the back door open together it
    # stays True until the shared bit clears.
    doors_locked: Optional[bool] = None       # FE:B6 b0 == 0
    driver_door_open: Optional[bool] = None   # FE:B6 b1 0x80
    passenger_door_open: Optional[bool] = None  # FE:B6 b1 0x40
    rear_door_open: Optional[bool] = None     # FE:B6 b1 0x04 (either rear door or the back door)
    back_door_open: Optional[bool] = None     # P: opener pulse + shared bit

    # Turn signals (io.turn_signal). NOT on BEAN or broadcast CAN on this car
    # (2026-11-17): the source is the light satellite's lamp inputs (ACC on
    # only); None while it does not report. turn_signal = steady driver intent "left" / "right" /
    # "hazard" / None (off or unknown; turn_signal_source None = unknown);
    # turn_lamp_left/right = the raw lamp level (blinks).
    turn_signal: Optional[str] = None
    turn_lamp_left: Optional[bool] = None
    turn_lamp_right: Optional[bool] = None
    turn_signal_source: Optional[str] = None
    
    # Temperatures
    ice_coolant_temp: Optional[float] = None  # Engine coolant temp (C)
    inverter_temp: Optional[float] = None     # Inverter/motor temp (C) - MG2 primary
    mg1_inverter_temp: Optional[float] = None # MG1 inverter temp (C)
    mg2_inverter_temp: Optional[float] = None # MG2 inverter temp (C)
    mg1_motor_temp: Optional[float] = None    # MG1 motor/generator temp (C)
    mg2_motor_temp: Optional[float] = None    # MG2 motor temp (C)
    converter_temp: Optional[float] = None    # DC-DC converter temp (C)
    
    # Motor/Generator RPMs
    mg1_rpm: Optional[int] = None             # MG1 (generator) RPM
    mg2_rpm: Optional[int] = None             # MG2 (traction motor) RPM
    
    # Torque values (from solicited PIDs)
    engine_load_percent: Optional[float] = None  # Engine load 0-100% (PID 0104, peak 115Nm@4200)
    mg2_torque: Optional[float] = None        # MG2 traction motor torque (Nm)
    mg1_torque: Optional[float] = None        # MG1 generator torque (Nm)
    regen_torque_actual: Optional[float] = None   # Actual regen braking torque (Nm)
    regen_torque_request: Optional[float] = None  # Requested regen braking torque (Nm)
    master_cylinder_torque: Optional[float] = None  # Brake master cylinder torque (Nm)
    
    # ICE RPM from hybrid ECU (21C3) - more granular than OBD-II
    ice_rpm_target: Optional[int] = None      # ICE target RPM (hybrid ECU command)
    ice_rpm_actual: Optional[int] = None      # ICE actual RPM (from hybrid ECU)
    
    # Engine data (solicited PIDs from ECU 07E0)
    intake_air_temp: Optional[float] = None       # Intake air temp, °C (PID 010F)
    maf_air_flow: Optional[float] = None          # MAF air flow, g/sec (PID 0110)
    lambda_ratio: Optional[float] = None          # Lambda ratio (PID 0124)
    o2_sensor_voltage: Optional[float] = None     # O2 sensor output, V (PID 0124)
    odometer_dtc_clear: Optional[int] = None      # Odometer since DTC clear, km (PID 0131)
    barometric_pressure: Optional[int] = None     # Barometric pressure, kPa (PID 0133)
    aux_battery_voltage: Optional[float] = None   # Aux battery voltage, V (PID 0142)
    ambient_air_temp: Optional[float] = None      # Ambient air temp, °C (PID 0146; diagnostic only, not outside temp)
    
    # Drive condition / shift sensors (from PID 21C3)
    drive_condition: Optional[int] = None     # 0-6: hybrid drive mode (byte X)
    shift_sensor_position: Optional[float] = None  # Shift sensor position, 0-5V (byte AJ)
    
    # Hybrid ECU additional data (PID 21C4)
    aircon_power_kw: Optional[float] = None       # A/C consumption power, kW
    crank_position: Optional[float] = None        # Crank position, 0-100
    system_relay_1: Optional[bool] = None         # Main relay status 1 (H:0)
    system_relay_2: Optional[bool] = None         # Main relay status 2 (H:1)
    system_relay_3: Optional[bool] = None         # Main relay status 3 (H:2)
    engine_requests_a: Optional[int] = None       # Engine request bitmask byte A (PID 21C4)
    engine_requests_b: Optional[int] = None       # Engine request bitmask byte B (PID 21C4)
    
    # Cruise control (io.cruise_fusion; docs/BEAN_SIGNALS.md §1, decoded on
    # the 2026-11-16 cruise drive). Sources: solicited 21D3 (1 Hz), BEAN 62:C8
    # (main switch, fastest), CAN 0x5C8 (its gateway copy, ~3 s late) and CAN
    # 0x120 b4 bit 7 (engaged, ~2 s late). All unknown when every source is silent.
    cruise_active: bool = False               # cruise controlling the car (21D3 D bit 6 / 0x120)
    cruise_set_speed: Optional[int] = None    # set speed km/h while engaged (21D3 B)
    cruise_memory_speed: Optional[int] = None # resume speed km/h: 21D3 B, kept after a cancel
                                              # until the car is slower than ~35 km/h (0 = none)
    cruise_main_switch: Optional[bool] = None # main switch on (62:C8 b1 0x10 / 0x5C8 b2 0x10 / 21D3 D 0x0F)
    cruise_drive_request: Optional[int] = None  # 21D3 C raw 0..~110: rises while cruise pulls,
                                              # 0 when coasting or not engaged (meaning probable)
    # Stalk / brake as the HV ECU sees them at the last 21D3 poll (E byte, C;
    # sampled at 1 Hz: short taps are mostly missed). None = unknown.
    cruise_switch_set_coast: Optional[bool] = None   # E 0x10
    cruise_switch_res_acc: Optional[bool] = None     # E 0x08
    cruise_brake_inputs: Optional[int] = None        # E bits 0-2 raw (7 = pedal pressed)
    cruise_5c8_debug: Optional[str] = None    # Raw 0x5C8 debug: hex bytes + data[2] bits
    # PLACEHOLDER (no bit meanings known yet): raw BEAN 62:C8 and CAN 0x5C8
    # (its gateway copy) and their last changes, so a drive with cruise in
    # use yields data. Each change: {"ts", "src": "bean:62C8"|"can:5C8", "data"}.
    cruise_raw_62c8: Optional[str] = None
    cruise_raw_changes: tuple = ()
    
    @property
    def is_parked(self) -> bool:
        """Check if vehicle is in PARK."""
        return self.gear == GearPosition.PARK
    
    @property
    def is_driving(self) -> bool:
        """Check if vehicle is in a driving gear."""
        return self.gear in (GearPosition.DRIVE, GearPosition.REVERSE, GearPosition.B)


@dataclass(frozen=True)
class EnergyState:
    """
    Hybrid energy system state.
    
    Represents battery, motor, and energy flow.
    """
    battery_soc: float = 0.6       # State of charge (0.0-1.0)
    battery_temp: Optional[float] = None  # Battery pack temp (C)
    hv_battery_voltage: Optional[float] = None  # HV battery voltage (V)
    hv_battery_current: Optional[float] = None  # HV battery current (A)
    
    # Battery cell data
    battery_delta_soc: Optional[float] = None  # Delta between min/max cell SOC
    battery_min_cell_temp: Optional[float] = None
    battery_max_cell_temp: Optional[float] = None
    block_voltages: Optional[tuple] = None  # 14 block voltages from PID 21CE (V)
    block_resistances: Optional[tuple] = None # 14 block internal resistances from PID 21D0 (Ohm)
    battery_fan_speed: Optional[int] = None   # HV battery fan speed 0-6 (PID 21CF)
    
    # Power flow (positive = output/discharge, negative = input/charge)
    motor_power_kw: float = 0.0    # MG2 power
    generator_power_kw: float = 0.0  # MG1 power
    ice_power_kw: float = 0.0      # Engine power
    
    # 0x3B6 Energy Flow Flags
    flow_engine_to_wheels: bool = False
    flow_battery_to_motor: bool = False
    flow_motor_to_battery: bool = False
    flow_engine_to_battery: bool = False
    flow_battery_to_wheels: bool = False # Indirect

    # MFD energy-monitor arrows (AVC 1C6->110 00 E4 5F B9 F1 F2, AVC_MAP.md).
    # The MFD draws an MG node: engine->MG->battery is how charging is shown.
    flow_engine_to_mg: bool = False
    flow_mg_to_wheels: bool = False
    flow_wheels_to_mg: bool = False
    flow_battery_to_mg: bool = False
    flow_mg_to_battery: bool = False
    flow_source: Optional[str] = None  # "avc" | "can" | None (never set)
    
    # Derived states
    charging: bool = False         # Battery being charged
    discharging: bool = False      # Battery being discharged
    regen_active: bool = False     # Regenerative braking active
    
    @property
    def net_power_kw(self) -> float:
        """Net power to/from battery."""
        return self.motor_power_kw + self.generator_power_kw
    
    @property
    def battery_power_kw(self) -> Optional[float]:
        """Calculate battery power from voltage and current."""
        if self.hv_battery_voltage is not None and self.hv_battery_current is not None:
            return (self.hv_battery_voltage * self.hv_battery_current) / 1000.0
        return None


@dataclass(frozen=True)
class DynamicsState:
    """
    Vehicle dynamics state.
    
    Captures steering, acceleration, yaw, wheel data,
    headlight status, and SOC bar indicators.
    """
    # Steering (0x025)
    steering_angle: Optional[float] = None       # Steering wheel deg, + = left (CAN 0x025 x 1.5)
    steering_angle_raw: Optional[int] = None     # Raw 12-bit signed count
    
    # Accelerations, CAN 0x023 (two channels P, Q at +-45 deg; scales P):
    # longitudinal = 0.020 (P - Q) m/s², + = speeding up; lateral = 0.025
    # (P + Q) m/s², + = towards the left; road grade is included.
    longitudinal_accel_ms2: Optional[float] = None
    lateral_accel_ms2: Optional[float] = None
    lateral_accel_raw: Optional[int] = None      # P + Q counts (legacy raw view)
    longitudinal_accel_raw: Optional[int] = None # P - Q counts (legacy raw view)

    # Yaw rate, CAN 0x022 (two channels; ~0.25 deg/s per count, scale P),
    # + = turning left, standstill offset removed (re-estimated at every
    # standstill: io.dynamics_ingest). None when stale.
    yaw_rate_dps: Optional[float] = None
    yaw_rate_raw: Optional[int] = None           # channel 1 raw counts (no offset)
    yaw_rate_raw_2: Optional[int] = None         # channel 2 raw counts (no offset)
    yaw_offsets: Optional[tuple] = None          # (ch1, ch2) standstill offsets, counts
    
    # Wheel Speed (0x0B1 / 0x0B3, km/h per wheel)
    front_right_speed: float = 0.0
    front_left_speed: float = 0.0
    rear_right_speed: float = 0.0
    rear_left_speed: float = 0.0
    
    # Headlights (0x57F)
    headlight_state: str = "OFF"   # "OFF", "PARK", "LOW", "HIGH"
    parking_lights: bool = False
    low_beam: bool = False
    high_beam: bool = False        # bit 0x08 high beam lit (also during a flash, with low_beam)
    fog_front: bool = False        # front fog lamp (FE:7F b0 0x01)
    # A door is open (CAN 0x57F data[3] 0x80 = BEAN FE:7F b2 0x80). This was
    # mis-named ``drl_active`` until 2026-11-14.
    door_open: bool = False
    
    # SOC Bars & Events (0x529)
    soc_bars: int = 0              # 0-8 bars on MFD
    ev_mode_active: bool = False
    warning_triangle: bool = False


@dataclass(frozen=True)
class ConnectionState:
    """
    Gateway connection state.
    """
    connected: bool = False
    gateway_version: Optional[str] = None
    can_ready: bool = False
    avc_ready: bool = False
    last_message_time: Optional[float] = None
    # Liveness heartbeat (gateway firmware >= 2.28.0). The gateway is power-cycled
    # with ACC, so these let the UI show presence/liveness that survives every
    # reconnect: gateway_hb is the rolling 0-255 counter, gateway_uptime_s the
    # firmware uptime, last_heartbeat_time the host clock of the last GW_HB.
    gateway_hb: Optional[int] = None
    gateway_uptime_s: Optional[float] = None
    last_heartbeat_time: Optional[float] = None
    # Actual USB hub-port power state of the gateway board (from uhubctl), polled
    # by the backend so the UI can show/toggle it like the powerbox OUT rails.
    # None until first read; True = port powered, False = port cut.
    gateway_usb_power: Optional[bool] = None
    gateway_usb_power_desired: Optional[bool] = None
    # MFD video board (Pi Zero 2W USB-ethernet gadget) power manager mirror
    # (backend.mfd_power): manager phase, commanded hub-port power, ping result.
    mfd_state: str = ""
    mfd_usb_power: Optional[bool] = None
    mfd_reachable: Optional[bool] = None
    # MFD health/debug telemetry (backend.mfd_power; wall-clock timestamps)
    mfd_state_since: Optional[float] = None   # when the manager entered mfd_state
    mfd_last_ok_ping: Optional[float] = None  # last successful ping of the Pi
    mfd_power_cycles: int = 0                 # boot-timeout + watchdog VBUS cycles
    mfd_last_boot_s: Optional[float] = None   # last power-on -> reachable duration
    # comma.ai panda — the broadcast (unsolicited) CAN listener (io.panda_can).
    # Mirrored ~1 Hz by the backend; the gateway above carries solicited
    # traffic only. panda_safety_mode 0 = SILENT (bus monitor, no ACK/TX).
    panda_enabled: bool = False
    panda_connected: bool = False
    panda_serial: Optional[str] = None
    panda_fw: Optional[str] = None
    panda_safety_mode: Optional[int] = None
    panda_power_save: Optional[bool] = None
    panda_frames: int = 0                     # accepted frames since backend start
    panda_fps: Optional[float] = None         # rolling 1 s frame rate
    panda_bus_counts: Optional[Mapping[int, int]] = None  # frames per panda bus
    panda_last_frame_time: Optional[float] = None  # wall clock (display only)
    panda_last_error: Optional[str] = None
    panda_decoded: int = 0                    # frames the decoder knew
    panda_dispatched: int = 0                 # frames that updated the state
    panda_fw_format: Optional[str] = None     # USB CAN packet format seen ("v2"/"v4")
    panda_can_rx_errs: Optional[int] = None   # fw v9 health: CAN rx error counter
    panda_bench: Optional[Mapping[str, object]] = None  # gateway->panda loop latency (bench)


@dataclass(frozen=True)
class HostsState:
    """Statistics of the POCO computers (backend.host_stats) and the shared
    cooling decision. ``poco`` / ``poco2``: the latest record of each phone
    (temperatures, CPU and memory use, power; see backend/host_stats.py), with
    ``age_s`` added; ``None`` while a phone is off or silent. ``thermal``: the
    chassis fan decision over both phones (one heatpipe, one fan)."""
    poco: Optional[dict] = None
    poco2: Optional[dict] = None
    thermal: Optional[dict] = None


@dataclass(frozen=True)
class Poco2State:
    """Secondary POCO (``poco2``, headless slave on the ``prius`` AP), as seen
    by its power manager (backend.poco2_power): power button on the powerbox,
    clean shutdown / restart over SSH."""
    enabled: bool = False
    state: str = ""                      # unknown|off|booting|on|grace|shutting_down|boot_failed
    mode: str = "auto"                   # auto (follow ACC) | on | off
    host: str = ""
    reachable: Optional[bool] = None     # last ping
    ssh_ok: Optional[bool] = None        # an SSH command succeeded since the last boot
    state_since: Optional[float] = None  # wall clock
    last_ok_ping: Optional[float] = None
    presses: int = 0                     # button presses sent by the manager
    forced_restarts: int = 0
    boot_tries: int = 0
    last_boot_s: Optional[float] = None      # button press -> ping + SSH
    last_shutdown_s: Optional[float] = None  # power-off request -> silent and settled
    i_before_off_a: Optional[float] = None   # powerbox 12 V current before the power-off
    i_after_off_a: Optional[float] = None    # ... and after the phone went off
    off_drop_a: Optional[float] = None
    last_error: str = ""


@dataclass(frozen=True)
class RoadsenseState:
    """roadsense perception stack on this computer (backend.roadsense_power).

    Single-computer layout (2026-11-04): the stack (roadsense MIT core +
    roadsense-signs AGPL sign provider) runs on the same POCO as this backend,
    as systemd units under ``roadsense.target``, only while ACC is on. The
    backend starts/stops it over systemctl and probes its HTTP API; this slice
    mirrors that manager plus the phone's thermal zones (heat-model input).
    """
    enabled: bool = False
    state: str = ""                      # off|camera_on|starting|running|grace|stopping
    mode: str = "auto"                   # auto (follow ACC) | on | off
    desired: bool = False                # what the mode/ACC currently asks for
    camera_power: Optional[bool] = None  # camera hub relay (ch4) as commanded by the manager
    api_ok: Optional[bool] = None        # /v1/health answered on the last probe
    api_url: str = ""                    # roadsense API base URL (host-local view)
    api_port: int = 0                    # roadsense API port on this computer (ours is 8080)
    health: Optional[dict] = None        # trimmed /v1/health (fps, model_ms, env, speed_limit, ...)
    units: Optional[dict] = None         # systemd unit -> active state
    temps: Optional[dict] = None         # thermal zone type -> C (all zones, every tick)
    hottest_zone: Optional[str] = None
    hottest_c: Optional[float] = None
    state_since: Optional[float] = None  # wall clock of the last phase change
    last_api_ok: Optional[float] = None  # wall clock of the last good health probe
    restarts: int = 0                    # automatic/operator restarts since backend start
    last_error: Optional[str] = None
    # On-demand dashboard camera preview (backend.camera_preview): phase
    # off|powering|enumerating|waiting_for_frame|live|error, reason, source
    # stack|direct, leases, started_at, ttl_s, max_session_s, scaling.
    camera_preview: Optional[dict] = None
    # Position feeder -> roadsense mapd (backend.position_feeder; None while
    # BACKEND_POSITION_FEEDER is off): source, active, connected, sent /
    # dropped counts, motion (yaw_input, can_age_s), gnss (has_fix,
    # last_fix_age_s, counts). Field list: docs/POSITION_FEEDER.md section 6.
    position: Optional[dict] = None


@dataclass(frozen=True)
class DebugState:
    """Debug and Analysis state."""
    last_can_message: str = ""


@dataclass(frozen=True)
class InputState:
    """
    AVC-LAN input events (display buttons and touch, via io/avc_ingest.py).

    Tracks the last button press and touch event for UI visualization.
    """
    # Last button press
    last_button_code: int = 0
    last_button_name: str = ""
    last_button_time: float = 0.0
    button_press_count: int = 0
    
    # Last touch event
    last_touch_x: int = 0
    last_touch_y: int = 0
    last_touch_type: str = ""
    last_touch_time: float = 0.0
    touch_event_count: int = 0
    
    # Recent button history (for debugging)
    # Note: For immutable state, we track just the last few raw codes
    recent_buttons: tuple = ()  # Up to 5 recent button codes
    
    @property
    def touch_active(self) -> bool:
        """Check if touch is currently active (within last 500ms)."""
        import time
        return (time.time() - self.last_touch_time) < 0.5 if self.last_touch_time else False


@dataclass(frozen=True)
class AvcState:
    """AVC-LAN link + display state (gateway fw 3.x, AVC_MAP.md).

    Updated on change only (not per frame). ``screen`` is the display's
    active screen code from ``110->FFF 12 01 60 XX`` ("58" nav, "5F" energy,
    "5D" climate, "5E" audio, "56" info).
    """
    last_frame_time: float = 0.0
    screen: Optional[str] = None
    screen_name: str = ""
    lights_on: Optional[bool] = None        # 01 01 5B 40 / 01 01 5A 80 (event-only)
    touch_pressed: bool = False
    touch_x: int = 0
    touch_y: int = 0
    last_button: str = ""
    climate_raw: str = ""                   # last F3 b1..b6 (hex)
    energy_raw: str = ""                    # last B9 F1 F2 (hex)
    battery_bars: Optional[int] = None      # E4 5F B8 (provisional, user-confirmed)
    ev_cancelled: bool = False
    nav_emulation: str = "off"              # off | configured
    nav_screen_active: bool = False         # display currently on screen 58 (ours)
    nav_registered: bool = False            # display talks to 178 this bus session
    climate_queue: int = 0                  # pending remote climate presses


@dataclass(frozen=True)
class VisionState:
    """Dashcam vision: automatic-headlight recommendation (io/dashcam_ingest.py).

    Published every ~1 s by ``DashcamLightIngest`` when ``BACKEND_DASHCAM_URL``
    is set (disabled otherwise: ``enabled`` stays False, everything None).
    ``lights_recommended`` is a recommendation only; nothing switches the
    lamps. Rules and thresholds: vision/auto_lights.py, docs/DASHCAM_70MAI.md.
    ``environment`` / ``time_of_day`` / ``enclosed`` / ``weather`` come from
    vision/environment.py (10 s window; docs/VISION_ENVIRONMENT_MODEL_2026-10-19.md).
    The ``speed_limit_*`` / ``road_name`` / ``position_ok`` fields come from
    the speed-limit service (docs/VISION_ROADMAP.md 4.1); no GPS feeds it yet.
    """
    enabled: bool = False
    camera_ok: bool = False                   # last grab + feature extraction worked
    lights_recommended: Optional[bool] = None
    reason: str = ""                          # auto_lights reason (twilight, daylight, ...)
    confidence: Optional[float] = None        # 0..1 heuristic, display only
    sky_y: Optional[float] = None             # 30 s median, top-third Y (0..255)
    sky_chroma: Optional[float] = None        # 30 s median, |(U,V) - 128|
    sky_clip: Optional[float] = None          # 30 s median, sky share with Y > 250
    sun_elevation: Optional[float] = None     # degrees (position: GPS or BACKEND_HOME_LATLON)
    updated_at: float = 0.0
    # Environment model (vision/environment.py), None until a frame was classified.
    environment: Optional[str] = None         # day | dusk_dawn | night | enclosed
    time_of_day: Optional[str] = None         # day | dusk_dawn | night
    enclosed: Optional[bool] = None           # garage / tunnel / covered car park
    weather: Optional[str] = None             # clear | overcast | rainy | snowy; None = no confident call
    environment_confidence: Optional[float] = None   # 0..1, display only
    # Speed limit (vision/fusion/service.py: OSM map prior + camera sightings).
    # Set by SpeedLimitService.update(position), which the future GPS ingest calls.
    speed_limit_kmh: Optional[int] = None
    speed_limit_source: str = "none"          # map | map+camera | camera | default | none
    speed_limit_confidence: float = 0.0       # 0..1 heuristic, display only
    road_name: Optional[str] = None           # matched OSM way (name, else ref)
    position_ok: bool = False                 # valid GPS fix inside the map extract


@dataclass(frozen=True)
class DiagnosticsState:
    """
    OBD-II Diagnostic Trouble Code (DTC) state.
    
    Stores retrieved DTCs from various ECUs.
    DTCs are read on-demand via OBD-II Mode 03.
    """
    # Stored DTCs: tuple of (code_str, ecu_name) e.g. ("P0171", "ENGINE")
    stored_dtcs: tuple = ()        # Confirmed DTCs
    pending_dtcs: tuple = ()       # Pending DTCs (Mode 07)
    dtc_count: int = 0             # Total DTC count from Mode 01 PID 01
    mil_on: bool = False           # Malfunction Indicator Lamp status
    last_scan_time: Optional[float] = None  # Timestamp of last DTC scan
    scan_in_progress: bool = False
    # All-ECU diagnostics engine (cyberpunk_computer/diag, docs/TOYOTA_DIAGNOSTICS.md).
    # JSON-friendly mappings published by DiagEngine.state():
    ecus: Optional[Mapping[str, object]] = None       # per ECU: name, address, responded, dtcs[...], ...
    scan: Optional[Mapping[str, object]] = None       # scan progress / last report file
    vehicle: Optional[Mapping[str, object]] = None    # VIN etc. read from the ECUs
    last_read: Optional[Mapping[str, object]] = None  # result of the last diag_read
    autoclear: Optional[Mapping[str, object]] = None  # auto-clear whitelist, last action, counters
    diag_stats: Optional[Mapping[str, object]] = None


@dataclass(frozen=True)
class DisplayState:
    """
    Display settings state.
    
    Controls VFD and other display-related settings.
    """
    # Power chart time base in seconds
    # Options: 15, 60, 300, 900, 3600 (15s, 1m, 5m, 15m, 1h)
    power_chart_time_base: int = 60
    
    def with_time_base(self, seconds: int) -> "DisplayState":
        """Return new state with updated time base."""
        valid_options = [15, 60, 300, 900, 3600]
        if seconds in valid_options:
            return replace(self, power_chart_time_base=seconds)
        return self


@dataclass(frozen=True)
class VFDSatelliteState:
    """
    VFD Satellite Display state (Device ID 110).
    
    Contains pre-computed, normalized data for the VFD satellite display.
    This state is computed by the VFDDisplayRule and sent via egress
    to the VFD satellite device.
    
    All values are normalized for efficient transmission:
    - Power values: -1.0 to +1.0
    - Levels: 0.0 to 1.0 or integer liters
    - States: enums/booleans
    """
    # Energy data (normalized for transmission)
    mg_power: float = 0.0        # -1.0 to +1.0 (motor/generator)
    fuel_flow: float = 0.0       # 0.0 to 1.0 (normalized fuel consumption)
    brake: float = 0.0           # 0.0 to 1.0 (brake pressure)
    speed: float = 0.0           # 0.0 to 1.0 (normalized speed)
    battery_soc: float = 0.6     # 0.0 to 1.0 (state of charge)
    petrol_level: int = 30       # Liters (0-45)
    lpg_level: int = 45          # Liters (0-60)
    ice_running: bool = False    # ICE engine running
    
    # State flags
    active_fuel: str = "OFF"     # "OFF", "PTR", "LPG"
    gear: str = "P"              # "P", "R", "N", "D", "B"
    ready_mode: bool = False     # Vehicle READY mode
    
    # Configuration
    time_base: int = 60          # Power chart time base (seconds)
    brightness: int = 100        # Display brightness (0-100)
    
    # Transmission tracking
    last_energy_send_time: float = 0.0
    last_state_send_time: float = 0.0
    needs_config_send: bool = True  # Send config on startup/change


# Relay board channels (8-channel PCF8574 board, firmware >= 2.1: board relay N
# = firmware channel N; see powerbox/README.md ("Relay board")). Relay 1 is wired NC
# on the powerbox's OWN supply: energising it hard-restarts the powerbox (and
# drops every NO relay with it). It is not a load — the firmware refuses it in
# "relay" and only exposes it as the "hard_restart" command.
RELAY_CH_RESTART = 1      # powerbox self-restart relay (NC) — never a load
RELAY_CH_MFD = 2          # MFD Raspberry Pi Zero (ssh poweroff + wait before cut)
RELAY_CH_CAN_HUB = 3      # USB hub carrying the CAN gateway AND the comma.ai panda
RELAY_CH_CAM_HUB = 4      # USB hub (VIA): fvision dashcam / aux devices
RELAY_CH_RS485 = 5        # RS485 satellite power (was the OUT2 MOSFET rail)
# ch6-8: spare (ch6 was once reserved for a second POCO; single-computer layout since 2026-11-04)
RELAY_CHANNELS = 8


@dataclass(frozen=True)
class PowerboxState:
    """
    Powerbox state (second RP2040, device ids 200-202).

    The powerbox sits between the Prius 12 V electrical system and the POCO
    board computer. It reports:

    - the ignition switch position: ``acc_on`` (accessory/ON) plus the
      constant-battery line ``batt_present``;
    - INA219 telemetry on the computer's 12 V feed: bus ``system_voltage`` (the
      Prius aux battery), ``current_draw_a`` and ``power_draw_w`` consumed by the
      computer.

    The computer reacts to this: ACC drives the POCO power profile (full/low) and
    a sustained under-voltage triggers a clean local shutdown (the powerbox
    cannot cut power since firmware 2.0 — it only stops waking the POCO until
    ACC returns). All fields are populated by the ingress; ``undervoltage`` /
    ``shutdown_requested`` are set by the rules.
    """
    connected: bool = False           # powerbox link present (NDJSON seen)

    # Ignition switch
    acc_on: bool = False              # accessory / ON position
    batt_present: bool = True         # constant +12 V battery line present

    # INA219 telemetry on the computer's 12 V feed
    system_voltage: Optional[float] = None  # bus voltage = Prius 12 V aux battery (V)
    current_draw_a: Optional[float] = None  # computer current draw (A)
    power_draw_w: Optional[float] = None     # computer power consumption (W)
    poco_power_w: Optional[float] = None     # POCO phone internal power (W)

    # POCO thermal telemetry (sysfs thermal zones, °C)
    poco_core_temp: Optional[float] = None
    poco_ema_temp: Optional[float] = None    # max CPU/cluster temperature
    poco_gpu_temp: Optional[float] = None     # max GPU temperature

    # Chassis fan (4-wire, 25 kHz non-inverted PWM on powerbox GP29, tach GP28)
    fan_duty_pct: float = 0.0                 # commanded fan speed (0-100%)
    fan_override_pct: Optional[float] = None  # manual override (None = automatic)
    fan_rpm: Optional[int] = None             # measured tach RPM (firmware >= 2.0)

    # Environmental telemetry. Physical placement:
    #   bmp  = BMP280 @0x77 INSIDE the computer box — NOT FITTED (stays None)
    #   bmp2 = BMP280 @0x76 OUTSIDE the box (cabin ambient reference)
    #   aht  = AHT20 inside the box — NOT FITTED (stays None)
    bmp_t: Optional[float] = None     # box inside temperature (°C)
    bmp_p: Optional[float] = None     # box inside pressure (Pa)
    bmp2_t: Optional[float] = None    # outside-box / cabin ambient temperature (°C)
    bmp2_p: Optional[float] = None    # outside-box pressure (Pa)
    aht_t: Optional[float] = None     # box inside temperature, AHT20 (°C)
    aht_h: Optional[float] = None     # box inside relative humidity (%)
    energy_mah: Optional[float] = None

    # Rule-computed protection state
    undervoltage: bool = False        # voltage sustained below the cut threshold
    shutdown_requested: bool = False  # a clean POCO shutdown was requested
    shutdown_reason: str = ""
    # Active protection thresholds (UI-configurable, persisted; None until wired)
    uv_threshold: Optional[float] = None  # trip below this (V)
    uv_recover: Optional[float] = None    # flag clears above this (V)
    power_mode: str = "low"           # POCO CPU power profile (low|full)

    # Power-management mirror (from the powerbox STATUS heartbeat, fw >= 2.0).
    # There are no MOSFET rails any more: the box is always on, the main POCO
    # is only ever started through its power button, and pm_state is the
    # powerbox state machine: normal (wakes a dead POCO) | shutdown (host is
    # halting) | sleep (no wake presses until ACC rises or a wake command).
    poco_alive: Optional[bool] = None # powerbox sees a live POCO heartbeat
    poco2_alive: Optional[bool] = None # firmware "p2" echo (legacy field, no second POCO since 2026-11-04)
    pm_state: str = ""                # powerbox PM state: normal|shutdown|sleep
    powerbox_hb: Optional[int] = None # powerbox's rolling heartbeat counter (0-255)
    # Firmware boot diagnostics (fw >= 2.1): machine.reset_cause() of the
    # running firmware (1 = power-on/brown-out/hard_restart, 3 = watchdog),
    # its uptime, and how many POWERBOX_READY banners this backend has seen
    # (spontaneous resets show up here).
    reset_cause: Optional[int] = None
    uptime_s: Optional[int] = None
    boot_count: int = 0
    # Relay board states from the STATUS "rly" array: (ch1..ch8), True = load
    # powered, None = unknown / not a load. Read back from the PCF8574 by the
    # firmware. ch1 (restart relay) is always None; ch2=MFD Pi, ch3=CAN hub
    # (gateway + panda), ch4=camera hub, ch5=RS485 satellite power, ch6=secondary
    # POCO hub (reserved). None until the first STATUS with relay data.
    relays: Optional[tuple] = None
    # Firmware counters: drift repairs (lost write / PCF reset re-asserted)
    # and I2C errors on the relay expander.
    relay_fix_count: Optional[int] = None
    relay_err_count: Optional[int] = None
    # RS485 satellite rail = relay RELAY_CH_RS485, derived from ``relays`` by
    # the reducer so the satellite rules read one semantic field.
    rs485_power: Optional[bool] = None
    # Last BEAN transceiver bench result (fw >= 2.2.3, REST powerbox_bean):
    # the firmware ack fields ({"op":..., ...results}) plus "ts" (time.time()
    # of receipt), or {"error": "BEAN_ARGS"|"BEAN", "detail": ..., "ts": ...}.
    bean: Optional[Mapping] = None
    # Bench ACC override (fw >= 2.2.5, REST powerbox_acc_sim): True while the
    # firmware reports a simulated ACC (STATUS "acc_sim":1); the simulated
    # value itself is what acc_on shows. None until the first STATUS/ack.
    acc_sim: Optional[bool] = None
    # BEAN receiver (fw >= 2.3.0, device 203): {"enabled", "mode", firmware
    # counters (ok, crc, stuff, len, frm, trunc, ovf, edges, tb, skew, cpu,
    # ...), "fps" (frames/s over the last 5 s), "last_frame_ts", "ts",
    # "error"}. None until the first BEAN line / ack.
    bean_rx: Optional[Mapping] = None
    # Last BEAN transmitter reply (fw >= 2.4.0, REST powerbox_bean_tx): the
    # firmware ack fields ({"op","ok", and for a send "acked" (raw RSP bits,
    # 1 = ACK), "attempts", "lost_arb", "bit_err", "fault", "t_ms"; for an
    # edge test "rise_us", "fall_us", "runs"; a refusal "err" + "detail"})
    # plus "ts" (time.time() of receipt).
    bean_tx: Optional[Mapping] = None

    last_update_time: float = 0.0


@dataclass(frozen=True)
class ProvisionalBeanSignals:
    """PROVISIONAL BEAN decodes (docs/BEAN_SIGNALS.md §4, confidence "P").

    One strong correlation each, not yet confirmed by a second piece of
    evidence. Shown for the owner, never used by rules or other state.
    """
    ac_engine_heat_request: Optional[bool] = None   # 52:ED b1 0x80: A/C asks for ICE run (heat)
    cabin_temp_raw: Optional[int] = None            # 52:6D b0, scale unknown (~0.3-0.5 °C/count)
    avg_consumption_l100km: Optional[float] = None  # 52:A2 (CONFIRMED: vehicle.meter_avg_consumption_l100km; kept for readers)
    hv_ready: Optional[bool] = None                 # FE:29 b2 0x80
    p_locked: Optional[bool] = None                 # FE:50 0x80
    out_of_p: Optional[bool] = None                 # FE:50 0x08
    p_ecu_on: Optional[bool] = None                 # FE:50 0x04
    power_off_handshake: Optional[bool] = None      # FE:50 0x02
    hv_bus_voltage_v: Optional[float] = None        # 98:EC b5: V ~ 1.9 x + 102


@dataclass(frozen=True)
class HeadunitState:
    """Android head unit over the phone's adb link (backend.headunit,
    docs/HEADUNIT_INTEGRATION.md §8.3). ``enabled`` False = the module is off
    (BACKEND_HEADUNIT unset). ``volume`` is the unit's master level 0..63
    (also mirrored into ``audio.volume`` / ``audio.muted`` while present).
    ``agent``: the last alert intent sent {ts, id, tone, say, sent};
    ``sound``: the alert framework's head-unit sound sink status."""
    enabled: bool = False
    present: bool = False
    serial: str = ""
    volume: Optional[int] = None
    muted: Optional[bool] = None
    last_seen: float = 0.0
    agent: Mapping = field(default_factory=dict)
    error: str = ""
    counters: Mapping = field(default_factory=dict)
    sound: Mapping = field(default_factory=dict)


@dataclass(frozen=True)
class BeanState:
    """Toyota BEAN body bus as seen by the powerbox receiver (fw >= 2.3.0).

    ``messages``: "DST:MES" -> {dst, mes, pri, count, last_ts, data (hex),
    changes, period_ms}, CRC-good frames only. ``decoded``: named values from
    comm.bean.decode_known -> {value, ts, src} (docs/BEAN_SIGNALS.md §4;
    ``prov_*`` names are PROBABLE). The confirmed IG-ON signals are also
    written into vehicle/climate/dynamics by io.bean_ingest; the probable
    ones only into ``provisional``. The last frames themselves are NOT in the state
    (kept small for the 1 Hz publish): GET /api/v1/bean/frames.
    ``capture``: capture-log status {on, file, frames, bytes, name, dir}.
    """
    messages: Mapping[str, Mapping] = field(default_factory=dict)
    decoded: Mapping[str, Mapping] = field(default_factory=dict)
    frames_total: int = 0             # CRC-good frames received by the backend
    errors_total: int = 0             # failed frames received (rate-limited at source)
    last_frame_ts: float = 0.0
    rate_sec: int = 0                 # fps window: current epoch second
    rate_buckets: tuple = (0, 0, 0, 0, 0)   # frames per second, newest last
    capture: Mapping = field(default_factory=dict)
    last_mark: str = ""
    # PROBABLE decodes only (survey confidence "P"): for display and logging;
    # nothing in the backend may read these.
    provisional: ProvisionalBeanSignals = field(default_factory=ProvisionalBeanSignals)
    last_update_time: float = 0.0


@dataclass(frozen=True)
class SatelliteNode:
    """Virtual-twin model of one satellite (any transport; see docs/SATELLITES.md).

    ``desired_config`` holds the persisted per-satellite options (loaded from
    user settings at boot); ``reported_config`` mirrors what the satellite last
    acknowledged/reported. ``config_synced`` goes False whenever the node is
    (re)discovered after being offline — the config-sync supervisor then
    re-pushes ``desired_config`` so a satellite restart is reconfigured
    automatically.

    ``online`` = recent traffic, usable now. For BLE/Wi-Fi nodes it implies
    ``authenticated`` (the registry only marks a node online after the
    handshake on the current link). ``trusted`` = enrolled in the keychain
    (RS485 nodes are trusted by cabling). ``linked`` = a link/session is up
    (RS485: same as ``online``).
    """
    device_id: int = 0
    name: str = ""
    online: bool = False
    last_seen: float = 0.0            # time.time() of last ingress traffic
    boot_id: int = 0                  # bumps on every offline->online transition
    fw_version: str = ""
    config_synced: bool = False       # desired_config pushed since last boot
    desired_config: Mapping = field(default_factory=dict)
    reported_config: Mapping = field(default_factory=dict)
    # Multi-transport fields (docs/SATELLITES.md §5)
    transport: str = "rs485"          # rs485 | ble | wifi (derived from the id range)
    address: str = ""                 # RS485 id string, BLE MAC, Wi-Fi ip:port
    fp: Optional[str] = None          # Ed25519 key fingerprint (None for auth "none")
    trusted: bool = False             # enrolled in the keychain (RS485: by cabling)
    authenticated: bool = False       # handshake done on the current link
    linked: bool = False              # link/session up right now
    rssi: Optional[int] = None
    caps: tuple = ()                  # capability strings (serialized as a list)
    # Generic satellite telemetry (BLE/Wi-Fi ``status`` payloads, transport-
    # agnostic; docs/SATELLITES.md §5). ``telemetry`` is the last status
    # payload without its ``a`` key (replaced whole on every status);
    # ``telemetry_ts`` = time.time() it arrived (0 = never). Kept when the node
    # goes offline: clients grey it out using ``online`` + ``telemetry_ts``.
    telemetry: Mapping = field(default_factory=dict)
    telemetry_ts: float = 0.0
    # Last command acknowledgement from the satellite: {"cmd", "ok", "err"?, "ts"}.
    last_ack: Mapping = field(default_factory=dict)
    # UI manifest of the node, "<id>@<version>" ("" = none; docs/SATELLITES.md
    # §8): the latched telemetry key ``ui`` when that manifest is vendored,
    # else by caps (satellite_manifests.resolve_manifest). Clients fetch the
    # manifests from GET /api/v1/satellites/manifests.
    manifest: str = ""


@dataclass(frozen=True)
class SatelliteTransportInfo:
    """One entry of ``SatellitesState.transports`` (TransportStatus + its queue)."""
    available: bool = False
    state: str = "init"
    detail: str = ""
    last_discovery: float = 0.0
    queue_depth: int = 0
    active_job: str = ""
    require_auth: bool = True
    devices_seen: int = 0


@dataclass(frozen=True)
class SatelliteDiscovered:
    """A device seen on some transport that is not an enrolled node."""
    transport: str = ""
    address: str = ""                 # RS485: the device id as a string
    name: str = ""
    fp: Optional[str] = None
    rssi: Optional[int] = None
    last_seen: float = 0.0
    linked: bool = False
    pubkey: Optional[str] = None      # offered during auth (enrolable when set)
    sat_id: Optional[int] = None      # presented a valid certificate for this id


@dataclass(frozen=True)
class SatellitePairing:
    """Operator pairing window (BLE/Wi-Fi enrolment of unknown keys)."""
    open: bool = False
    until: float = 0.0                # time.time() when it closes (0 = closed)
    transport: Optional[str] = None   # None = every transport
    opened_at: float = 0.0            # time.time() when it opened (0 = closed)


@dataclass(frozen=True)
class SatellitesState:
    """RS485 satellite power management + per-node twin state.

    Power model (OUT2 rail): the rail is requested ON iff ``power_holders`` is
    non-empty. Holders are named wake-locks:

        * ``"acc"``      — held while the ignition (ACC) is on;
        * ``"queue"``    — held while the satellite job queue is non-empty
                            (plus a linger window to absorb bursts);
        * ``"manual:*"`` — operator/API holds.

    ``power_requested`` is the rule-computed desired OUT2 value (observability;
    the actual rail state is mirrored in ``powerbox.rs485_power``).
    """
    nodes: Mapping[int, SatelliteNode] = field(default_factory=dict)
    power_holders: FrozenSet[str] = frozenset()
    power_requested: bool = False
    # Job queue observability (fed by the SatelliteJobQueue executors):
    # sum of every transport queue's depth / first non-empty active job.
    queue_depth: int = 0
    active_job: str = ""
    # Multi-transport registry (docs/SATELLITES.md §5)
    transports: Mapping[str, SatelliteTransportInfo] = field(default_factory=dict)
    discovered: tuple = ()            # tuple of SatelliteDiscovered
    pairing: SatellitePairing = field(default_factory=SatellitePairing)
    # Result of the last operator command (satellite_enrol/forget/revoke/...):
    # {"op", "ok", "error", "ts", "sat_id"?}; commands are fire-and-forget
    # actions, so refusals are reported here (and in the journal).
    last_command: Mapping = field(default_factory=dict)
    last_update_time: float = 0.0


@dataclass(frozen=True)
class FuelLogState:
    """Fuelling log (cyberpunk_computer/fuel_log, docs/FUEL_LOG.md).

    Published by the backend's FuelLogService after every change and every
    ~30 s while the odometer moves. JSON-friendly mappings:
    ``entries`` = the last fills, newest first (id, ts, fuel, litres,
    price_per_l, total, full, odometer_km, odometer_source, ...);
    ``figures`` = fuel_log.model.compute_figures(); ``defaults`` = the add-flow
    defaults per fuel (last price / litres / total); ``last_command`` = result
    of the last fuel_log_* command ({op, ok, error, id, ts, warnings}).
    """
    enabled: bool = False
    entries: tuple = ()
    figures: Optional[Mapping[str, object]] = None
    defaults: Optional[Mapping[str, object]] = None
    last_command: Optional[Mapping[str, object]] = None
    count: int = 0
    updated_at: float = 0.0


@dataclass(frozen=True)
class AppState:
    """
    Complete application state.
    
    This is the single source of truth for the entire application.
    All UI components should derive their display from this state.
    All state modifications go through the Store.
    """
    audio: AudioState = field(default_factory=AudioState)
    climate: ClimateState = field(default_factory=ClimateState)
    vehicle: VehicleState = field(default_factory=VehicleState)
    energy: EnergyState = field(default_factory=EnergyState)
    dynamics: DynamicsState = field(default_factory=DynamicsState)
    connection: ConnectionState = field(default_factory=ConnectionState)
    debug: DebugState = field(default_factory=DebugState)
    input: InputState = field(default_factory=InputState)
    diagnostics: DiagnosticsState = field(default_factory=DiagnosticsState)
    display: DisplayState = field(default_factory=DisplayState)
    vfd_satellite: VFDSatelliteState = field(default_factory=VFDSatelliteState)
    powerbox: PowerboxState = field(default_factory=PowerboxState)
    satellites: SatellitesState = field(default_factory=SatellitesState)
    avc: AvcState = field(default_factory=AvcState)
    vision: VisionState = field(default_factory=VisionState)
    roadsense: RoadsenseState = field(default_factory=RoadsenseState)
    poco2: Poco2State = field(default_factory=Poco2State)
    hosts: HostsState = field(default_factory=HostsState)
    bean: BeanState = field(default_factory=BeanState)
    headunit: HeadunitState = field(default_factory=HeadunitState)
    fuel_log: FuelLogState = field(default_factory=FuelLogState)

    # UI-only state (not from vehicle)
    screen_brightness: int = 100
    ambient_hue: int = 180
    ambient_saturation: int = 100
    ambient_brightness: int = 50
    
    def __post_init__(self):
        """Ensure nested states are properly initialized."""
        # frozen=True handles immutability
        pass
