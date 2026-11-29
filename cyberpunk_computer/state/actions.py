"""
Actions - Commands that modify state.

Actions are simple data objects that describe what happened.
They are processed by the Store to create new state.

Action types:
- From Gateway: Data received from vehicle (AVC-LAN, CAN)
- From UI: User interaction (button press, value change)
- Internal: Application logic (timeouts, calculations)
"""

from dataclasses import dataclass
from enum import Enum, auto
from typing import Any, Dict, List, Optional, Tuple


class ActionType(Enum):
    """All possible action types."""
    
    # Audio actions
    SET_VOLUME = auto()
    SET_BASS = auto()
    SET_MID = auto()
    SET_TREBLE = auto()
    SET_BALANCE = auto()
    SET_FADER = auto()
    SET_MUTE = auto()
    SET_AUDIO_SOURCE = auto()
    
    # Climate actions
    SET_TARGET_TEMP = auto()
    SET_FAN_SPEED = auto()
    SET_AC = auto()
    SET_AUTO_MODE = auto()
    SET_RECIRCULATION = auto()
    SET_DEFROST = auto()
    SET_INSIDE_TEMP = auto()
    SET_OUTSIDE_TEMP = auto()
    
    # Vehicle actions
    SET_READY_MODE = auto()
    SET_PARK_MODE = auto()
    SET_GEAR = auto()
    SET_SPEED = auto()
    SET_ICE_RUNNING = auto()
    SET_EV_MODE = auto()
    SET_RPM = auto()                # ICE RPM (source-agnostic: solicited OBD-II, unsolicited CAN, etc.)
    # Note: SET_SOLICITED_RPM removed — use SET_RPM regardless of data source
    SET_ICE_COOLANT_TEMP = auto()
    SET_INVERTER_TEMP = auto()
    SET_HYBRID_TEMPS = auto()       # MG1/MG2 inverter + motor temps, converter temp
    SET_MG_RPMS = auto()            # MG1/MG2 RPM values
    SET_DRIVETRAIN_TORQUES = auto()  # MG1/MG2/regen/master cylinder torques + ICE RPM + drive state
    SET_ENGINE_DATA = auto()          # Engine PIDs: intake temp, MAF, lambda, O2, barometric, aux volt, ambient
    SET_HYBRID_EXTRAS = auto()        # PID 21C4: aircon power, crank, relays, request bitmasks
    SET_CRUISE_CONTROL = auto()      # Cruise control state (active, set speed)
    SET_THROTTLE_POSITION = auto()
    SET_BRAKE_PRESSED = auto()
    SET_FUEL_LEVEL = auto()
    SET_LPG_LEVEL = auto()
    SET_ACTIVE_FUEL = auto()
    SET_FUEL_FLOW = auto() # Instant fuel flow rate (L/h)
    SET_INSTANT_CONSUMPTION = auto() # Calculated instant consumption
    SET_TRIP_FUEL_CONSUMED = auto() # Cumulative trip fuel consumed (L)
    
    # Energy actions
    SET_BATTERY_SOC = auto()
    SET_CHARGING_STATE = auto()
    SET_POWER_FLOW = auto()  # General power flow KW values
    SET_ENERGY_FLOW_FLAGS = auto() # New: 0x3B6 directional arrows
    SET_REGEN_STATE = auto()
    SET_BATTERY_VOLTAGE = auto()
    SET_BATTERY_CURRENT = auto()
    SET_BATTERY_TEMP = auto()
    SET_BATTERY_MAX_TEMP = auto() # New: Byte 5 of 0x3CB
    SET_BATTERY_DELTA_SOC = auto()  # Delta between min/max cell blocks
    SET_BLOCK_VOLTAGES = auto()      # 14 block voltages from PID 21CE
    SET_BLOCK_RESISTANCES = auto()   # 14 block internal resistances from PID 21D0
    SET_BATTERY_FAN_SPEED = auto()   # HV battery fan speed 0-6 (PID 21CF)
    
    # Dynamics actions
    SET_STEERING_ANGLE = auto()
    SET_ACCELERATION = auto()
    SET_YAW_RATE = auto()
    SET_WHEEL_SPEED = auto()
    SET_HEADLIGHT_STATUS = auto()
    SET_SOC_BARS_EVENT = auto()
    
    # Connection actions
    SET_CONNECTION_STATE = auto()
    GATEWAY_READY = auto()
    GATEWAY_DISCONNECTED = auto()
    
    # UI actions
    SET_SCREEN_BRIGHTNESS = auto()
    SET_AMBIENT_COLOR = auto()
    SET_POWER_CHART_TIME_BASE = auto()
    SET_GATEWAY_USB_POWER = auto()
    SET_PANDA_STATE = auto()  # partial update of the panda fields in ConnectionState
    GATEWAY_CAN_TX = auto()   # raw CAN frame through the gateway (bench only)
    DTC_COMMAND = auto()      # request a DTC scan / clear (backend runs it)
    PANDA_BENCH = auto()      # bench bookkeeping (reset counters)
    SET_MFD_STATUS = auto()  # MFD video board power manager status (backend)
    SET_ROADSENSE_STATE = auto()  # partial update of RoadsenseState (backend.roadsense_power)
    SET_POCO2_STATE = auto()  # partial update of Poco2State (backend.poco2_power)
    SET_HOST_STATS = auto()   # partial update of HostsState (backend.host_stats, shared fan)
    
    # VFD Satellite actions (device 110)
    UPDATE_VFD_SATELLITE = auto()  # Update VFD computed state

    # Powerbox actions (second RP2040, devices 200-202)
    SET_POWERBOX_TELEMETRY = auto()    # INA219 voltage/current/power
    SET_POWERBOX_IGNITION = auto()     # ACC + constant battery line
    SET_POWERBOX_CONNECTION = auto()   # powerbox link present/absent
    SET_POWERBOX_UNDERVOLTAGE = auto() # sustained under-voltage flag (rule)
    SET_UNDERVOLTAGE_CONFIG = auto()   # runtime UV protection thresholds (UI)
    POWERBOX_I2C_SCAN = auto()         # request a live I2C bus rescan (diagnostic)
    REQUEST_POWERBOX_SHUTDOWN = auto() # ask powerbox to cut POCO power (rule)
    SET_POWERBOX_POWER_MODE = auto()   # POCO CPU power profile (rule)
    SET_POWERBOX_POWER_STATUS = auto()
    SET_POCO_TELEMETRY = auto() # OUT1/2/3 + POCO heartbeat (powerbox STATUS)
    POWERBOX_BUTTON = auto()          # press a POCO power button via the powerbox
    POWERBOX_HARD_RESTART = auto()    # powerbox self-power-cut (restart relay)
    POWERBOX_BEAN = auto()            # BEAN transceiver bench op (fw >= 2.2.3)
    SET_POWERBOX_BEAN = auto()        # mirror of the last BEAN bench result
    POWERBOX_ACC_SIM = auto()         # bench ACC override (fw >= 2.2.5)
    POWERBOX_BEAN_RX = auto()         # BEAN receiver control (fw >= 2.3.0)
    POWERBOX_BEAN_TX_ENABLE = auto()  # arm/disarm the BEAN TX guard (60 s, bench)
    POWERBOX_BEAN_TX = auto()         # BEAN transmitter op (fw >= 2.4.0)
    SET_POWERBOX_BEAN_TX = auto()     # mirror of the last BEAN transmitter reply
    POWERBOX_BEAN_WAKE = auto()       # wake the sleeping body bus (safe FE:48)
    SET_BEAN_RX = auto()              # decoded BEAN frames/stats/ack from the powerbox
    SET_PASSIVE_SIGNALS = auto()      # BEAN/CAN-copy values without a dedicated action
    BEAN_CAPTURE = auto()             # start/stop the BEAN capture log
    BEAN_MARK = auto()                # event mark in the BEAN capture log
    SET_BEAN_CAPTURE = auto()         # capture log status mirror
    SET_RELAY = auto()                # relay board load channel (PCF8574 ch 2-8)
    MFD_HOLD = auto()                 # operator hold: keep the MFD board on (bench/test)
    HEADUNIT_COMMAND = auto()         # head unit audio command (backend.headunit)
    SET_HEADUNIT_STATE = auto()       # head unit status mirror (volume, mute, presence)
    ROADSENSE_MODE = auto()           # roadsense stack operator mode (auto|on|off)
    POCO2_MODE = auto()               # secondary POCO operator mode (auto|on|off)
    POCO2_RESTART = auto()            # secondary POCO restart (ssh, or forced via the button)
    ROADSENSE_RESTART = auto()        # restart roadsense.target
    INPUT_EVENT = auto()              # human-interface event (frontend/satellite HID)
    SET_FAN_OVERRIDE = auto()   # manual chassis-fan override (None = auto)

    # RS485 satellite power management + twin (devices 100+)
    SATELLITE_POWER_HOLD = auto()      # acquire/release a named OUT2 wake-lock
    SET_SATELLITE_POWER = auto()       # rule-computed desired OUT2 (observability)
    UPDATE_SATELLITE_NODE = auto()     # presence/config updates for one node
    SET_SATELLITE_QUEUE = auto()       # job-queue depth + active job (observability)
    ENQUEUE_SATELLITE_COMMAND = auto() # submit a command job to the satellite queue
    REMOVE_SATELLITE_NODE = auto()     # drop a twin node (forget/revoke)
    SET_SATELLITE_REGISTRY = auto()    # transports/discovered/pairing mirror (registry)
    SATELLITE_REGISTRY_COMMAND = auto() # operator command for the registry (discover/pair/enrol/...)

    # AVC Input actions (buttons and touch)
    AVC_BUTTON_PRESS = auto()
    AVC_BUTTON_RELEASE = auto()
    AVC_TOUCH_EVENT = auto()
    SET_AVC_CLIMATE = auto()       # climate ECU status/setpoint from AVC (1C6->110 E0 5D F3/F5)
    SET_AVC_BATTERY_INFO = auto()  # battery bars / EV mode from AVC (E4 5F B8)
    SET_AVC_STATE = auto()         # AVC link/display state (screen, lights, touch, nav emulation)
    CLIMATE_BUTTON = auto()        # remote climate button press request (UI -> AVC-LAN)

    # Vision (dashcam auto-light recommendation)
    SET_VISION_STATE = auto()      # partial update of VisionState (io/dashcam_ingest.py)
    
    # Debug/Analysis actions
    UPDATE_DEBUG_INFO = auto()
    
    # Diagnostics actions
    SET_STORED_DTCS = auto()       # OBD-II Mode 03 stored DTCs
    SET_PENDING_DTCS = auto()      # OBD-II Mode 07 pending DTCs
    SET_DTC_SCAN_STATE = auto()    # Scan in progress / complete
    CLEAR_DTCS = auto()            # Clear all DTCs (Mode 04)
    DIAG_COMMAND = auto()          # all-ECU diagnostics request (diag.actions.DiagCommandAction)
    SET_DIAG_STATE = auto()        # all-ECU diagnostics results (diag.actions.SetDiagStateAction)

    # Fuelling log (cyberpunk_computer/fuel_log, docs/FUEL_LOG.md)
    FUEL_LOG_COMMAND = auto()      # add / undo / edit_last (fuel_log.actions.FuelLogCommandAction)
    SET_FUEL_LOG_STATE = auto()    # entries + figures (fuel_log.actions.SetFuelLogStateAction)
    
    # Batch action
    BATCH = auto()


class ActionSource(Enum):
    """Source of action - for middleware routing."""
    GATEWAY = auto()   # From vehicle (don't echo back)
    UI = auto()        # From user (send to vehicle)
    INTERNAL = auto()  # From app logic


@dataclass
class Action:
    """
    Base action class.
    
    All actions have a type and optional source.
    Source determines if action should be sent to Gateway.
    """
    type: ActionType
    source: ActionSource = ActionSource.INTERNAL
    
    def __repr__(self) -> str:
        return f"{self.__class__.__name__}(type={self.type.name})"


# ─────────────────────────────────────────────────────────────────────────────
# Audio Actions
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class SetVolumeAction(Action):
    """Set audio volume (0-63)."""
    volume: int = 0
    
    def __init__(self, volume: int, source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SET_VOLUME, source)
        self.volume = volume


@dataclass
class SetBassAction(Action):
    """Set bass level (-5 to +5)."""
    bass: int = 0
    
    def __init__(self, bass: int, source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SET_BASS, source)
        self.bass = bass


@dataclass
class SetMidAction(Action):
    """Set mid level (-5 to +5)."""
    mid: int = 0
    
    def __init__(self, mid: int, source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SET_MID, source)
        self.mid = mid


@dataclass
class SetTrebleAction(Action):
    """Set treble level (-5 to +5)."""
    treble: int = 0
    
    def __init__(self, treble: int, source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SET_TREBLE, source)
        self.treble = treble


@dataclass
class SetBalanceAction(Action):
    """Set balance (-7 to +7, negative=left)."""
    balance: int = 0
    
    def __init__(self, balance: int, source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SET_BALANCE, source)
        self.balance = balance


@dataclass
class SetFaderAction(Action):
    """Set fader (-7 to +7, negative=rear)."""
    fader: int = 0
    
    def __init__(self, fader: int, source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SET_FADER, source)
        self.fader = fader


@dataclass
class SetMuteAction(Action):
    """Set mute state."""
    muted: bool = False
    
    def __init__(self, muted: bool, source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SET_MUTE, source)
        self.muted = muted


# ─────────────────────────────────────────────────────────────────────────────
# Climate Actions
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class SetTargetTempAction(Action):
    """Set target temperature (18-28°C)."""
    temp: float = 22.0
    
    def __init__(self, temp: float, source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SET_TARGET_TEMP, source)
        self.temp = temp


@dataclass
class SetFanSpeedAction(Action):
    """Set fan speed (0-7)."""
    speed: int = 0
    
    def __init__(self, speed: int, source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SET_FAN_SPEED, source)
        self.speed = speed


@dataclass
class SetACAction(Action):
    """Set AC on/off."""
    ac_on: bool = False
    
    def __init__(self, ac_on: bool, source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SET_AC, source)
        self.ac_on = ac_on


@dataclass
class SetAutoModeAction(Action):
    """Set climate auto mode."""
    auto_mode: bool = False
    
    def __init__(self, auto_mode: bool, source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SET_AUTO_MODE, source)
        self.auto_mode = auto_mode


@dataclass
class SetRecirculationAction(Action):
    """Set air recirculation on/off."""
    recirculation: bool = False
    
    def __init__(self, recirculation: bool, source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SET_RECIRCULATION, source)
        self.recirculation = recirculation


@dataclass
class SetAirDirectionAction(Action):
    """Set air direction (0=FACE, 1=FACE+FEET, 2=FEET, 3=DEFROST)."""
    direction: int = 0
    
    def __init__(self, direction: int, source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SET_DEFROST, source)  # Reuse defrost type for now
        self.direction = direction


@dataclass
class SetOutsideTempAction(Action):
    """Set outside temperature. AVC-LAN only (``1C6->110 00 E0 5D F7``,
    io/avc_ingest.py); ``None`` clears it when the AVC value goes stale."""
    temp: Optional[float] = None
    
    def __init__(self, temp: Optional[float], source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SET_OUTSIDE_TEMP, source)
        self.temp = temp


# ─────────────────────────────────────────────────────────────────────────────
# Vehicle Actions
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class SetReadyModeAction(Action):
    """Set vehicle READY mode state."""
    ready: bool = False
    
    def __init__(self, ready: bool, source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SET_READY_MODE, source)
        self.ready = ready


@dataclass
class SetParkModeAction(Action):
    """Set vehicle park mode (gear position)."""
    parked: bool = True
    
    def __init__(self, parked: bool, source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SET_PARK_MODE, source)
        self.parked = parked
        
@dataclass
class SetGearAction(Action):
    """Set vehicle gear position."""
    from .app_state import GearPosition
    gear: GearPosition = GearPosition.PARK
    
    def __init__(self, gear: GearPosition, source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SET_GEAR, source)
        self.gear = gear

@dataclass
class SetICERunningAction(Action):
    """
    Set ICE (Internal Combustion Engine) running state.
    
    Written by the engine-running gate (comm.engine_gate) in io/ingress.py;
    ``origin`` names the gate source (rpm / bean / bean_inj / can / avc).
    """
    running: bool = False
    origin: Optional[str] = None
    
    def __init__(self, running: bool, source: ActionSource = ActionSource.INTERNAL,
                 origin: Optional[str] = None):
        super().__init__(ActionType.SET_ICE_RUNNING, source)
        self.running = running
        self.origin = origin


# ─────────────────────────────────────────────────────────────────────────────
# Energy Actions
@dataclass
class SetThrottlePositionAction(Action):
    """Set throttle pedal position (0-100%)."""
    position: int = 0
    
    def __init__(self, position: int, source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SET_THROTTLE_POSITION, source)
        self.position = position


@dataclass
class SetCruiseControlAction(Action):
    """Cruise control state (io.cruise_fusion: 21D3 + BEAN 62:C8 + CAN 0x5C8 /
    0x120; docs/BEAN_SIGNALS.md §1). None = no change; ``clear`` resets every
    cruise field to unknown (all sources silent)."""
    cruise_active: Optional[bool] = None
    cruise_set_speed: Optional[int] = None
    cruise_memory_speed: Optional[int] = None
    cruise_main_switch: Optional[bool] = None
    cruise_drive_request: Optional[int] = None
    cruise_5c8_debug: Optional[str] = None
    cruise_switch_set_coast: Optional[bool] = None
    cruise_switch_res_acc: Optional[bool] = None
    cruise_brake_inputs: Optional[int] = None
    clear: bool = False

    def __init__(
        self,
        cruise_active: Optional[bool] = None,
        cruise_set_speed: Optional[int] = None,
        cruise_memory_speed: Optional[int] = None,
        cruise_main_switch: Optional[bool] = None,
        cruise_drive_request: Optional[int] = None,
        cruise_5c8_debug: Optional[str] = None,
        cruise_switch_set_coast: Optional[bool] = None,
        cruise_switch_res_acc: Optional[bool] = None,
        cruise_brake_inputs: Optional[int] = None,
        clear: bool = False,
        source: ActionSource = ActionSource.INTERNAL,
    ):
        super().__init__(ActionType.SET_CRUISE_CONTROL, source)
        self.cruise_switch_set_coast = cruise_switch_set_coast
        self.cruise_switch_res_acc = cruise_switch_res_acc
        self.cruise_brake_inputs = cruise_brake_inputs
        self.cruise_active = cruise_active
        self.cruise_set_speed = cruise_set_speed
        self.cruise_memory_speed = cruise_memory_speed
        self.cruise_main_switch = cruise_main_switch
        self.cruise_drive_request = cruise_drive_request
        self.cruise_5c8_debug = cruise_5c8_debug
        self.clear = clear


@dataclass
class SetBrakePressedAction(Action):
    """Set brake pedal pressure (0-127)."""
    pressure: int = 0
    
    def __init__(self, pressure: int, source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SET_BRAKE_PRESSED, source)
        self.pressure = pressure


@dataclass
class SetFuelLevelAction(Action):
    """Set fuel level in liters."""
    liters: int = 0
    
    def __init__(self, liters: int, source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SET_FUEL_LEVEL, source)
        self.liters = liters


@dataclass
class SetLpgLevelAction(Action):
    """Set LPG fuel level in liters."""
    liters: int = 0
    
    def __init__(self, liters: int, source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SET_LPG_LEVEL, source)
        self.liters = liters


@dataclass
class SetActiveFuelAction(Action):
    """Set active fuel type (OFF, PETROL, LPG)."""
    fuel_type: str = "OFF"  # "OFF", "PETROL", "LPG"
    
    def __init__(self, fuel_type: str, source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SET_ACTIVE_FUEL, source)
        self.fuel_type = fuel_type.upper()


# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class SetFuelFlowAction(Action):
    """Set instant fuel flow rate (L/h)."""
    flow_rate: float = 0.0
    
    def __init__(self, flow_rate: float, source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SET_FUEL_FLOW, source)
        self.flow_rate = flow_rate


@dataclass
class SetInstantConsumptionAction(Action):
    """Set the displayed instant consumption (``origin``: "meter" /
    "computed") and our own computed L/100 km."""
    value: float = 0.0
    unit: str = "L/h"
    
    def __init__(self, value: float, unit: str = "L/h", source: ActionSource = ActionSource.INTERNAL,
                 origin: Optional[str] = None, computed_l100km: Optional[float] = None):
        super().__init__(ActionType.SET_INSTANT_CONSUMPTION, source)
        self.value = value
        self.unit = unit
        self.origin = origin
        self.computed_l100km = computed_l100km


#: "leave this field as it is" for :class:`SetTripFuelConsumedAction`.
KEEP = object()


@dataclass
class SetTripFuelConsumedAction(Action):
    """Set our per-drive fuel (liters); optionally the drive distance, the
    drive average and the meter cross-check litres (KEEP = unchanged)."""
    liters: float = 0.0
    
    def __init__(self, liters: float, source: ActionSource = ActionSource.INTERNAL,
                 drive_distance_km: Any = KEEP, drive_avg_l100km: Any = KEEP,
                 meter_trip_fuel_l: Any = KEEP):
        super().__init__(ActionType.SET_TRIP_FUEL_CONSUMED, source)
        self.liters = liters
        self.drive_distance_km = drive_distance_km
        self.drive_avg_l100km = drive_avg_l100km
        self.meter_trip_fuel_l = meter_trip_fuel_l


@dataclass
class SetEnergyFlowFlagsAction(Action):
    """Set energy flow direction flags (0x3B6)."""
    engine_to_wheels: bool = False
    battery_to_motor: bool = False
    motor_to_battery: bool = False
    engine_to_battery: bool = False
    battery_to_wheels: bool = False
    
    def __init__(self, 
                 engine_to_wheels: bool = False,
                 battery_to_motor: bool = False,
                 motor_to_battery: bool = False,
                 engine_to_battery: bool = False,
                 battery_to_wheels: bool = False,
                 source: ActionSource = ActionSource.INTERNAL,
                 *,
                 engine_to_mg: Optional[bool] = None,
                 mg_to_wheels: Optional[bool] = None,
                 wheels_to_mg: Optional[bool] = None,
                 battery_to_mg: Optional[bool] = None,
                 mg_to_battery: Optional[bool] = None,
                 origin: Optional[str] = None):
        super().__init__(ActionType.SET_ENERGY_FLOW_FLAGS, source)
        self.engine_to_wheels = engine_to_wheels
        self.battery_to_motor = battery_to_motor
        self.motor_to_battery = motor_to_battery
        self.engine_to_battery = engine_to_battery
        self.battery_to_wheels = battery_to_wheels
        # MFD-model arrows (AVC B9); None = not provided by this source
        self.engine_to_mg = engine_to_mg
        self.mg_to_wheels = mg_to_wheels
        self.wheels_to_mg = wheels_to_mg
        self.battery_to_mg = battery_to_mg
        self.mg_to_battery = mg_to_battery
        self.origin = origin

@dataclass
class SetBatteryMaxTempAction(Action):
    """Set battery max temperature."""
    temp: float = 0.0
    
    def __init__(self, temp: float, source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SET_BATTERY_MAX_TEMP, source)
        self.temp = temp

@dataclass
class SetBatterySOCAction(Action):
    """Set battery state of charge (0.0-1.0)."""
    soc: float = 0.6
    
    def __init__(self, soc: float, source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SET_BATTERY_SOC, source)
        self.soc = soc


@dataclass
class SetChargingStateAction(Action):
    """Set charging/discharging state."""
    charging: bool = False
    discharging: bool = False
    
    def __init__(self, charging: bool = False, discharging: bool = False,
                 source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SET_CHARGING_STATE, source)
        self.charging = charging
        self.discharging = discharging


@dataclass
class SetBatteryVoltageAction(Action):
    """Set HV battery voltage."""
    voltage: float = 0.0
    
    def __init__(self, voltage: float, source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SET_BATTERY_VOLTAGE, source)
        self.voltage = voltage


@dataclass
class SetBatteryCurrentAction(Action):
    """Set HV battery current (positive = discharge, negative = charge)."""
    current: float = 0.0
    
    def __init__(self, current: float, source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SET_BATTERY_CURRENT, source)
        self.current = current


@dataclass
class SetBatteryTempAction(Action):
    """Set battery temperature."""
    temp: float = 0.0
    
    def __init__(self, temp: float, source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SET_BATTERY_TEMP, source)
        self.temp = temp


@dataclass
class SetBatteryDeltaSOCAction(Action):
    """Set battery delta SOC (difference between min/max cell blocks in %)."""
    delta_soc: float = 0.0
    
    def __init__(self, delta_soc: float, source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SET_BATTERY_DELTA_SOC, source)
        self.delta_soc = delta_soc


@dataclass
class SetBlockVoltagesAction(Action):
    """Set 14 HV battery block voltages from PID 21CE."""
    voltages: tuple = ()  # Tuple of 14 floats (V)
    
    def __init__(self, voltages: tuple, source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SET_BLOCK_VOLTAGES, source)
        self.voltages = voltages


@dataclass
class SetBlockResistancesAction(Action):
    """Set 14 HV battery block internal resistances from PID 21D0."""
    resistances: tuple = ()  # Tuple of 14 floats (Ohm)

    def __init__(self, resistances: tuple, source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SET_BLOCK_RESISTANCES, source)
        self.resistances = resistances


@dataclass
class SetBatteryFanSpeedAction(Action):
    """Set HV battery fan speed (0-6) from PID 21CF."""
    fan_speed: int = 0

    def __init__(self, fan_speed: int, source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SET_BATTERY_FAN_SPEED, source)
        self.fan_speed = fan_speed


@dataclass
class SetRPMAction(Action):
    """Set ICE RPM.
    
    Source-agnostic: can be populated by solicited OBD-II PID 010C,
    unsolicited CAN frames, or any other source. The Virtual Twin model
    only cares about the value, not the communication protocol.
    """
    rpm: int = 0
    
    def __init__(self, rpm: int, source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SET_RPM, source)
        self.rpm = rpm


@dataclass
class SetSpeedAction(Action):
    """Set vehicle speed in km/h."""
    speed_kmh: float = 0.0
    
    def __init__(self, speed_kmh: float, source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SET_SPEED, source)
        self.speed_kmh = speed_kmh


@dataclass
class SetICECoolantTempAction(Action):
    """Set ICE coolant temperature."""
    temp: float = 0.0
    
    def __init__(self, temp: float, source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SET_ICE_COOLANT_TEMP, source)
        self.temp = temp


@dataclass
class SetInverterTempAction(Action):
    """Set inverter/motor temperature."""
    temp: float = 0.0
    
    def __init__(self, temp: float, source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SET_INVERTER_TEMP, source)
        self.temp = temp


@dataclass
class SetHybridTempsAction(Action):
    """Set MG1/MG2 inverter and motor temperatures, converter temp."""
    mg1_inverter_temp: Optional[float] = None
    mg2_inverter_temp: Optional[float] = None
    mg1_motor_temp: Optional[float] = None
    mg2_motor_temp: Optional[float] = None
    converter_temp: Optional[float] = None
    
    def __init__(self, mg1_inverter_temp: Optional[float] = None,
                 mg2_inverter_temp: Optional[float] = None,
                 mg1_motor_temp: Optional[float] = None,
                 mg2_motor_temp: Optional[float] = None,
                 converter_temp: Optional[float] = None,
                 source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SET_HYBRID_TEMPS, source)
        self.mg1_inverter_temp = mg1_inverter_temp
        self.mg2_inverter_temp = mg2_inverter_temp
        self.mg1_motor_temp = mg1_motor_temp
        self.mg2_motor_temp = mg2_motor_temp
        self.converter_temp = converter_temp


@dataclass
class SetMGRPMsAction(Action):
    """Set MG1/MG2 RPM values."""
    mg1_rpm: Optional[int] = None
    mg2_rpm: Optional[int] = None
    
    def __init__(self, mg1_rpm: Optional[int] = None,
                 mg2_rpm: Optional[int] = None,
                 source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SET_MG_RPMS, source)
        self.mg1_rpm = mg1_rpm
        self.mg2_rpm = mg2_rpm


@dataclass
class SetDrivetrainTorquesAction(Action):
    """Set drivetrain torques, ICE RPM, engine load, and drive condition."""
    engine_load_percent: Optional[float] = None  # Engine load 0-100% (PID 0104)
    mg2_torque: Optional[float] = None          # MG2 traction motor torque (Nm)
    mg1_torque: Optional[float] = None          # MG1 generator torque (Nm)
    regen_torque_actual: Optional[float] = None
    regen_torque_request: Optional[float] = None
    master_cylinder_torque: Optional[float] = None
    ice_rpm_target: Optional[int] = None
    ice_rpm_actual: Optional[int] = None
    drive_condition: Optional[int] = None       # 0-6
    shift_sensor_position: Optional[float] = None  # 0-5V

    def __init__(
        self,
        engine_load_percent: Optional[float] = None,
        mg2_torque: Optional[float] = None,
        mg1_torque: Optional[float] = None,
        regen_torque_actual: Optional[float] = None,
        regen_torque_request: Optional[float] = None,
        master_cylinder_torque: Optional[float] = None,
        ice_rpm_target: Optional[int] = None,
        ice_rpm_actual: Optional[int] = None,
        drive_condition: Optional[int] = None,
        shift_sensor_position: Optional[float] = None,
        source: ActionSource = ActionSource.INTERNAL,
    ):
        super().__init__(ActionType.SET_DRIVETRAIN_TORQUES, source)
        self.engine_load_percent = engine_load_percent
        self.mg2_torque = mg2_torque
        self.mg1_torque = mg1_torque
        self.regen_torque_actual = regen_torque_actual
        self.regen_torque_request = regen_torque_request
        self.master_cylinder_torque = master_cylinder_torque
        self.ice_rpm_target = ice_rpm_target
        self.ice_rpm_actual = ice_rpm_actual
        self.drive_condition = drive_condition
        self.shift_sensor_position = shift_sensor_position


@dataclass
class SetEngineDataAction(Action):
    """Set engine ECU telemetry from solicited OBD-II PIDs."""
    intake_air_temp: Optional[float] = None       # PID 010F, °C
    maf_air_flow: Optional[float] = None          # PID 0110, g/sec
    lambda_ratio: Optional[float] = None          # PID 0124
    o2_sensor_voltage: Optional[float] = None     # PID 0124, V
    odometer_dtc_clear: Optional[int] = None      # PID 0131, km
    barometric_pressure: Optional[int] = None     # PID 0133, kPa
    aux_battery_voltage: Optional[float] = None   # PID 0142, V
    ambient_air_temp: Optional[float] = None      # PID 0146, °C

    def __init__(
        self,
        intake_air_temp: Optional[float] = None,
        maf_air_flow: Optional[float] = None,
        lambda_ratio: Optional[float] = None,
        o2_sensor_voltage: Optional[float] = None,
        odometer_dtc_clear: Optional[int] = None,
        barometric_pressure: Optional[int] = None,
        aux_battery_voltage: Optional[float] = None,
        ambient_air_temp: Optional[float] = None,
        source: ActionSource = ActionSource.INTERNAL,
    ):
        super().__init__(ActionType.SET_ENGINE_DATA, source)
        self.intake_air_temp = intake_air_temp
        self.maf_air_flow = maf_air_flow
        self.lambda_ratio = lambda_ratio
        self.o2_sensor_voltage = o2_sensor_voltage
        self.odometer_dtc_clear = odometer_dtc_clear
        self.barometric_pressure = barometric_pressure
        self.aux_battery_voltage = aux_battery_voltage
        self.ambient_air_temp = ambient_air_temp


@dataclass
class SetHybridExtrasAction(Action):
    """Set hybrid ECU PID 21C4 extra fields."""
    aircon_power_kw: Optional[float] = None       # 0-5 kW
    crank_position: Optional[float] = None        # 0-100
    system_relay_1: Optional[bool] = None         # H:0
    system_relay_2: Optional[bool] = None         # H:1
    system_relay_3: Optional[bool] = None         # H:2
    engine_requests_a: Optional[int] = None       # Byte A bitmask
    engine_requests_b: Optional[int] = None       # Byte B bitmask

    def __init__(
        self,
        aircon_power_kw: Optional[float] = None,
        crank_position: Optional[float] = None,
        system_relay_1: Optional[bool] = None,
        system_relay_2: Optional[bool] = None,
        system_relay_3: Optional[bool] = None,
        engine_requests_a: Optional[int] = None,
        engine_requests_b: Optional[int] = None,
        source: ActionSource = ActionSource.INTERNAL,
    ):
        super().__init__(ActionType.SET_HYBRID_EXTRAS, source)
        self.aircon_power_kw = aircon_power_kw
        self.crank_position = crank_position
        self.system_relay_1 = system_relay_1
        self.system_relay_2 = system_relay_2
        self.system_relay_3 = system_relay_3
        self.engine_requests_a = engine_requests_a
        self.engine_requests_b = engine_requests_b


# ─────────────────────────────────────────────────────────────────────────────
# Dynamics Actions
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class SetSteeringAngleAction(Action):
    """Set steering wheel angle (degrees of steering wheel, positive = left)."""
    angle: float = 0.0
    angle_raw: int = 0
    
    def __init__(self, angle: float, angle_raw: int = 0,
                 source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SET_STEERING_ANGLE, source)
        self.angle = angle
        self.angle_raw = angle_raw


@dataclass
class SetAccelerationAction(Action):
    """Set lateral/longitudinal acceleration (raw uncalibrated values)."""
    lateral_raw: Optional[int] = None
    longitudinal_raw: Optional[int] = None
    
    def __init__(self, lateral_raw: Optional[int] = None,
                 longitudinal_raw: Optional[int] = None,
                 source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SET_ACCELERATION, source)
        self.lateral_raw = lateral_raw
        self.longitudinal_raw = longitudinal_raw


@dataclass
class SetYawRateAction(Action):
    """Set yaw rate (raw uncalibrated value)."""
    yaw_rate_raw: int = 0
    
    def __init__(self, yaw_rate_raw: int = 0,
                 source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SET_YAW_RATE, source)
        self.yaw_rate_raw = yaw_rate_raw


@dataclass
class SetWheelSpeedAction(Action):
    """Set individual wheel speed values (km/h) from CAN 0xB1/0xB3."""
    front_right: Optional[float] = None
    front_left: Optional[float] = None
    rear_right: Optional[float] = None
    rear_left: Optional[float] = None
    
    def __init__(self, front_right: Optional[float] = None,
                 front_left: Optional[float] = None,
                 rear_right: Optional[float] = None,
                 rear_left: Optional[float] = None,
                 source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SET_WHEEL_SPEED, source)
        self.front_right = front_right
        self.front_left = front_left
        self.rear_right = rear_right
        self.rear_left = rear_left


@dataclass
class SetHeadlightStatusAction(Action):
    """Set lamp + door-open status from CAN 0x57F or BEAN FE:7F (same bytes).

    ``door_open`` replaced the mis-named ``drl_active`` (2026-11-14): the bit
    is FE:7F byte 2 0x80, "a door is open"."""
    headlight_state: str = "OFF"  # "OFF", "PARK", "LOW", "HIGH"
    parking_lights: bool = False
    low_beam: bool = False
    high_beam: bool = False
    fog_front: bool = False
    door_open: bool = False

    def __init__(self, headlight_state: str = "OFF",
                 parking_lights: bool = False,
                 low_beam: bool = False,
                 high_beam: bool = False,
                 door_open: bool = False,
                 fog_front: bool = False,
                 source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SET_HEADLIGHT_STATUS, source)
        self.headlight_state = headlight_state
        self.parking_lights = parking_lights
        self.low_beam = low_beam
        self.high_beam = high_beam
        self.fog_front = fog_front
        self.door_open = door_open


@dataclass
class SetSOCBarsEventAction(Action):
    """Set SOC bars and event flags from CAN 0x529."""
    soc_bars: int = 0          # 0-8
    ev_mode_active: bool = False
    warning_triangle: bool = False
    
    def __init__(self, soc_bars: int = 0,
                 ev_mode_active: bool = False,
                 warning_triangle: bool = False,
                 source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SET_SOC_BARS_EVENT, source)
        self.soc_bars = soc_bars
        self.ev_mode_active = ev_mode_active
        self.warning_triangle = warning_triangle


# ─────────────────────────────────────────────────────────────────────────────
# Connection Actions
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class SetConnectionStateAction(Action):
    """Set gateway connection state."""
    connected: bool = False
    gateway_version: Optional[str] = None
    
    def __init__(self, connected: bool, gateway_version: Optional[str] = None,
                 can_ready: Optional[bool] = None,
                 gateway_hb: Optional[int] = None,
                 gateway_uptime_s: Optional[float] = None,
                 last_heartbeat_time: Optional[float] = None,
                 last_message_time: Optional[float] = None,
                 source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SET_CONNECTION_STATE, source)
        self.connected = connected
        self.gateway_version = gateway_version
        self.can_ready = can_ready
        self.gateway_hb = gateway_hb
        self.gateway_uptime_s = gateway_uptime_s
        self.last_heartbeat_time = last_heartbeat_time
        self.last_message_time = last_message_time


class GatewayCanTxAction(Action):
    """Ask the gateway to transmit one raw CAN frame (``{"a":"tx"}``). Bench
    tool for the panda<->gateway loop on an isolated segment; never used in
    normal operation (the gateway's active traffic is the solicited set)."""

    def __init__(self, can_id: int, data: bytes, bench: bool = True,
                 source: ActionSource = ActionSource.UI):
        super().__init__(ActionType.GATEWAY_CAN_TX, source)
        self.can_id = int(can_id)
        self.data = bytes(data)
        self.bench = bench


class DtcCommandAction(Action):
    """Ask the backend to scan (Mode 03 stored / 07 pending) or clear (Mode 04)
    DTCs. The MFD is a remote frontend without a gateway link, so its DTC
    screen sends this as the ``dtc`` command; the backend runs the scan."""

    OPS = ("scan", "scan_pending", "clear")

    def __init__(self, op: str, source: ActionSource = ActionSource.UI):
        super().__init__(ActionType.DTC_COMMAND, source)
        if op not in self.OPS:
            raise ValueError("dtc op must be one of %s" % (self.OPS,))
        self.op = op


class PandaBenchAction(Action):
    """Reset the gateway->panda bench counters."""

    def __init__(self, reset: bool = True, source: ActionSource = ActionSource.UI):
        super().__init__(ActionType.PANDA_BENCH, source)
        self.reset = reset


class SetPandaStateAction(Action):
    """Partial update of the ``panda_*`` fields of ConnectionState (backend
    mirror of io.panda_can; only the given fields change)."""

    def __init__(self, source: ActionSource = ActionSource.INTERNAL, **fields):
        super().__init__(ActionType.SET_PANDA_STATE, source)
        self.fields = fields


# ─────────────────────────────────────────────────────────────────────────────
# Debug Actions
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class UpdateDebugInfoAction(Action):
    """Update debug/analysis information."""
    last_can_message: Optional[str] = None
    
    def __init__(
        self, 
        last_can_message: Optional[str] = None,
        source: ActionSource = ActionSource.INTERNAL
    ):
        super().__init__(ActionType.UPDATE_DEBUG_INFO, source)
        self.last_can_message = last_can_message


# ─────────────────────────────────────────────────────────────────────────────
# AVC Input Actions (Buttons and Touch)
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class AVCButtonPressAction(Action):
    """
    Display hardware/info button from AVC-LAN (``110->178 00 25 58 84/80``,
    comm.avc ``NavButton``; see docs/AVC_BACKEND.md).
    ``button_name`` is the decoded key; ``is_press`` False on release.
    """
    button_code: int = 0           # Combined code (byte2 << 8 | byte3)
    modifier: int = 0              # Modifier byte
    suffix: int = 0                # Suffix byte
    is_press: bool = True          # True=press, False=release
    raw_data: List[int] = None     # Raw bytes for analysis
    button_name: str = ""          # Human-readable name (if known)
    
    def __init__(
        self, 
        button_code: int,
        modifier: int = 0,
        suffix: int = 0,
        is_press: bool = True,
        raw_data: List[int] = None,
        button_name: str = "",
        source: ActionSource = ActionSource.GATEWAY
    ):
        super().__init__(ActionType.AVC_BUTTON_PRESS, source)
        self.button_code = button_code
        self.modifier = modifier
        self.suffix = suffix
        self.is_press = is_press
        self.raw_data = raw_data or []
        self.button_name = button_name


@dataclass
class AVCTouchEventAction(Action):
    """
    Display touch from AVC-LAN (``110->178 00 21 24 78 X Y X Y``, comm.avc
    ``Touch``). ``x``/``y`` are calibrated panel pixels (0..479, 0..239).
    """
    x: int = 0                     # panel X (0..479)
    y: int = 0                     # panel Y (0..239)
    touch_type: str = "unknown"    # "press" | "release"
    raw_data: List[int] = None     # frame data bytes
    
    def __init__(
        self,
        x: int = 0,
        y: int = 0,
        touch_type: str = "unknown",
        raw_data: List[int] = None,
        source: ActionSource = ActionSource.GATEWAY
    ):
        super().__init__(ActionType.AVC_TOUCH_EVENT, source)
        self.x = x
        self.y = y
        self.touch_type = touch_type
        self.raw_data = raw_data or []



# ─────────────────────────────────────────────────────────────────────────────
# Diagnostics Actions
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class SetStoredDTCsAction(Action):
    """Set stored DTCs from OBD-II Mode 03 scan."""
    dtcs: tuple = ()       # Tuple of (code_str, ecu_name) pairs
    mil_on: bool = False   # MIL lamp status
    
    def __init__(self, dtcs: tuple, mil_on: bool = False, source: ActionSource = ActionSource.GATEWAY):
        super().__init__(ActionType.SET_STORED_DTCS, source)
        self.dtcs = dtcs
        self.mil_on = mil_on


@dataclass
class SetPendingDTCsAction(Action):
    """Set pending DTCs from OBD-II Mode 07 scan."""
    dtcs: tuple = ()  # Tuple of (code_str, ecu_name) pairs
    
    def __init__(self, dtcs: tuple, source: ActionSource = ActionSource.GATEWAY):
        super().__init__(ActionType.SET_PENDING_DTCS, source)
        self.dtcs = dtcs


@dataclass
class SetDTCScanStateAction(Action):
    """Set DTC scan state (in progress / complete)."""
    in_progress: bool = False
    
    def __init__(self, in_progress: bool, source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SET_DTC_SCAN_STATE, source)
        self.in_progress = in_progress


# ─────────────────────────────────────────────────────────────────────────────
# Display Actions
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class SetPowerChartTimeBaseAction(Action):
    """
    Set power chart time base.
    
    Valid options: 15, 60, 300, 900, 3600 seconds (15s, 1m, 5m, 15m, 1h)
    """
    time_base: int = 60
    
    def __init__(self, time_base: int, source: ActionSource = ActionSource.UI):
        super().__init__(ActionType.SET_POWER_CHART_TIME_BASE, source)
        self.time_base = time_base


# ─────────────────────────────────────────────────────────────────────────────
# VFD Satellite Actions
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class UpdateVFDSatelliteAction(Action):
    """
    Update VFD Satellite display state (Device ID 110).
    
    This action updates the pre-computed VFD state that will be
    sent to the VFD satellite device via egress.
    
    Fields are optional - only set fields will be updated.
    """
    # Energy data
    mg_power: float = None
    fuel_flow: float = None
    brake: float = None
    speed: float = None
    battery_soc: float = None
    petrol_level: int = None
    lpg_level: int = None
    ice_running: bool = None
    
    # State flags
    active_fuel: str = None  # "OFF", "PTR", "LPG"
    gear: str = None         # "P", "R", "N", "D", "B"
    ready_mode: bool = None
    
    # Configuration
    time_base: int = None
    brightness: int = None
    
    # Transmission tracking
    last_energy_send_time: float = None
    last_state_send_time: float = None
    needs_config_send: bool = None
    
    def __init__(
        self,
        source: ActionSource = ActionSource.INTERNAL,
        **kwargs
    ):
        super().__init__(ActionType.UPDATE_VFD_SATELLITE, source)
        for key, value in kwargs.items():
            if hasattr(self, key):
                setattr(self, key, value)


# ─────────────────────────────────────────────────────────────────────────────
# Powerbox Actions (second RP2040, devices 200-202)
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class SetPowerboxTelemetryAction(Action):
    """INA219 telemetry on the computer's 12 V feed."""
    voltage: Optional[float] = None  # bus voltage = Prius 12 V aux battery (V)
    current: Optional[float] = None  # computer current draw (A)
    power: Optional[float] = None    # computer power consumption (W)
    bmp_t: Optional[float] = None    # BMP280 @0x77 — box inside temperature
    bmp_p: Optional[float] = None
    bmp2_t: Optional[float] = None   # BMP280 @0x76 — outside-box / cabin ambient
    bmp2_p: Optional[float] = None
    aht_t: Optional[float] = None    # AHT20 on powerbox — box inside
    aht_h: Optional[float] = None
    energy_mah: Optional[float] = None

    def __init__(
        self,
        voltage: Optional[float] = None,
        current: Optional[float] = None,
        power: Optional[float] = None,
        bmp_t: Optional[float] = None,
        bmp_p: Optional[float] = None,
        bmp2_t: Optional[float] = None,
        bmp2_p: Optional[float] = None,
        aht_t: Optional[float] = None,
        aht_h: Optional[float] = None,
        energy_mah: Optional[float] = None,
        source: ActionSource = ActionSource.GATEWAY,
    ):
        super().__init__(ActionType.SET_POWERBOX_TELEMETRY, source)
        self.voltage = voltage
        self.current = current
        self.power = power
        self.bmp_t = bmp_t
        self.bmp_p = bmp_p
        self.bmp2_t = bmp2_t
        self.bmp2_p = bmp2_p
        self.aht_t = aht_t
        self.aht_h = aht_h
        self.energy_mah = energy_mah


@dataclass
class SetPowerboxIgnitionAction(Action):
    """Ignition switch: ACC/ON position + constant battery line."""
    acc_on: bool = False
    batt_present: bool = True

    def __init__(
        self,
        acc_on: bool,
        batt_present: bool = True,
        source: ActionSource = ActionSource.GATEWAY,
    ):
        super().__init__(ActionType.SET_POWERBOX_IGNITION, source)
        self.acc_on = acc_on
        self.batt_present = batt_present


@dataclass
class SetPowerboxConnectionAction(Action):
    """Powerbox link present/absent.

    ``boot=True`` marks a genuine POWERBOX_READY banner (the firmware just
    (re)booted: every NO relay has dropped and the backend must re-assert its
    wanted relay states); ``reset_cause`` is the firmware's
    ``machine.reset_cause()`` when it reports one.
    """
    connected: bool = False
    boot: bool = False
    reset_cause: Optional[int] = None

    def __init__(self, connected: bool, boot: bool = False,
                 reset_cause: Optional[int] = None,
                 source: ActionSource = ActionSource.GATEWAY):
        super().__init__(ActionType.SET_POWERBOX_CONNECTION, source)
        self.connected = connected
        self.boot = bool(boot)
        self.reset_cause = reset_cause


@dataclass
class SetPowerboxUndervoltageAction(Action):
    """Sustained under-voltage flag (set by the protection rule)."""
    undervoltage: bool = False

    def __init__(self, undervoltage: bool, source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SET_POWERBOX_UNDERVOLTAGE, source)
        self.undervoltage = undervoltage


@dataclass
class PowerboxI2cScanAction(Action):
    """Request a live I2C bus rescan from the powerbox (diagnostic; the
    result lands in the journal as an I2C_SCAN system message)."""

    def __init__(self, source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.POWERBOX_I2C_SCAN, source)


@dataclass
class SetUndervoltageConfigAction(Action):
    """Set the runtime under-voltage protection thresholds (UI-configurable)."""
    threshold: float = 10.5
    recover: float = 11.0

    def __init__(self, threshold: float, recover: float, source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SET_UNDERVOLTAGE_CONFIG, source)
        self.threshold = threshold
        self.recover = recover


@dataclass
class RequestPowerboxShutdownAction(Action):
    """Ask the powerbox to cut POCO power (set by the protection rule)."""
    reason: str = ""

    def __init__(self, reason: str = "", source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.REQUEST_POWERBOX_SHUTDOWN, source)
        self.reason = reason


@dataclass
class SetPowerboxPowerModeAction(Action):
    """Set the POCO CPU power profile (set by the PowerModeRule)."""
    mode: str = "full"

    def __init__(self, mode: str, source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SET_POWERBOX_POWER_MODE, source)
        self.mode = mode


@dataclass
class SetPowerboxPowerStatusAction(Action):
    """Mirror the powerbox STATUS heartbeat (firmware >= 2.0).

    Populated from the firmware's periodic STATUS message
    (``{"msg":"STATUS","hb":n,"acc":1,"poco":1,"p2":0,"pm":"normal","rc":1,
    "up":123,"fan":40,"rpm":2100,"rly":[null,1,...],"rly_fix":0,"rly_err":0}``).
    Any field left None is not updated. ``relays`` entries may be None
    (unknown / not a load — ch1 is the powerbox restart relay).
    """
    poco_alive: Optional[bool] = None
    poco2_alive: Optional[bool] = None
    pm_state: Optional[str] = None
    hb: Optional[int] = None
    relays: Optional[tuple] = None    # relay states (ch1..ch8), True=powered, None=unknown
    fan_pct: Optional[float] = None   # fan speed the firmware is applying
    fan_rpm: Optional[int] = None     # measured tach RPM
    reset_cause: Optional[int] = None # machine.reset_cause() of the running firmware
    uptime_s: Optional[int] = None    # firmware uptime (s)
    relay_fix_count: Optional[int] = None  # relay drift repairs since boot
    relay_err_count: Optional[int] = None  # relay expander I2C errors since boot
    acc_sim: Optional[bool] = None    # bench ACC override active (fw >= 2.2.5)

    def __init__(
        self,
        poco_alive: Optional[bool] = None,
        pm_state: Optional[str] = None,
        hb: Optional[int] = None,
        relays: Optional[tuple] = None,
        poco2_alive: Optional[bool] = None,
        fan_pct: Optional[float] = None,
        fan_rpm: Optional[int] = None,
        reset_cause: Optional[int] = None,
        uptime_s: Optional[int] = None,
        relay_fix_count: Optional[int] = None,
        relay_err_count: Optional[int] = None,
        acc_sim: Optional[bool] = None,
        source: ActionSource = ActionSource.GATEWAY,
    ):
        super().__init__(ActionType.SET_POWERBOX_POWER_STATUS, source)
        self.acc_sim = acc_sim
        self.poco_alive = poco_alive
        self.poco2_alive = poco2_alive
        self.pm_state = pm_state
        self.hb = hb
        self.relays = tuple(relays) if relays is not None else None
        self.fan_pct = fan_pct
        self.fan_rpm = fan_rpm
        self.reset_cause = reset_cause
        self.uptime_s = uptime_s
        self.relay_fix_count = relay_fix_count
        self.relay_err_count = relay_err_count


# ─────────────────────────────────────────────────────────────────────────────
# Batch Action
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class BatchAction(Action):
    """
    Batch multiple actions together.

    Useful for atomic updates from a single gateway message
    that affects multiple state slices.
    """
    actions: List[Action] = None

    def __init__(self, actions: List[Action], source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.BATCH, source)
        self.actions = actions or []

@dataclass
class SetPocoTelemetryAction(Action):
    """Internal POCO phone battery + thermal telemetry."""
    poco_power_w: Optional[float] = None
    poco_core_temp: Optional[float] = None
    poco_ema_temp: Optional[float] = None
    poco_gpu_temp: Optional[float] = None
    fan_duty_pct: Optional[float] = None

    def __init__(
        self,
        poco_power_w: Optional[float] = None,
        poco_core_temp: Optional[float] = None,
        poco_gpu_temp: Optional[float] = None,
        poco_ema_temp: Optional[float] = None,
        fan_duty_pct: Optional[float] = None,
        source: ActionSource = ActionSource.INTERNAL,
    ):
        super().__init__(ActionType.SET_POCO_TELEMETRY, source)
        self.poco_power_w = poco_power_w
        self.poco_core_temp = poco_core_temp
        self.poco_gpu_temp = poco_gpu_temp
        self.poco_ema_temp = poco_ema_temp
        self.fan_duty_pct = fan_duty_pct

class PowerboxButtonAction(Action):
    """Press a POCO power button through the powerbox.

    ``poco`` 1 = main computer, 2 = secondary; ``ms`` is the hold: 6000 powers
    an off phone on, 35000 force-resets a frozen one, a few hundred ms is a
    plain key press (ignored by the main POCO's logind).
    """
    def __init__(self, poco: int = 1, ms: int = 6000,
                 source: ActionSource = ActionSource.UI):
        super().__init__(ActionType.POWERBOX_BUTTON, source)
        self.poco = 2 if int(poco) == 2 else 1
        self.ms = int(ms)


class SetRelayAction(Action):
    """Set a relay-board load channel (PCF8574 ch 2-8; ch2 = MFD Pi, ch3 =
    CAN hub (gateway + panda), ch4 = camera hub, ch5 = RS485 rail, ch6 =
    secondary POCO hub (reserved), ch7/8 spare).

    ch1 is the powerbox's own restart relay and is REFUSED (use
    PowerboxHardRestartAction). The CAN hub (ch3), MFD Pi (ch2) and the RS485
    rail (ch5) are owned by their managers/rules — UI toggles for those go
    through SetGatewayUsbPowerAction, the MFD manager and a manual satellite
    hold instead. State mirror comes from the powerbox STATUS ``rly``
    telemetry (PowerboxState.relays).
    """
    def __init__(self, channel: int, on: bool, source: ActionSource = ActionSource.UI):
        super().__init__(ActionType.SET_RELAY, source)
        self.channel = channel
        self.on = on


class PowerboxHardRestartAction(Action):
    """Hard-restart the powerbox through its NC self-supply relay (ch1).

    The firmware acks, then cuts its own power ~0.3 s later; it is back
    ~5 s after that (3 s of safe-boot). Relay VCC comes from the RP2040, so
    EVERY NO relay drops with it: the MFD Pi (hard cut — prefer a clean MFD
    shutdown first), the CAN hub (gateway + panda) and the camera hub all lose
    power and come back OFF; the backend re-asserts its wanted relay states on
    the POWERBOX_READY banner.
    """
    def __init__(self, source: ActionSource = ActionSource.UI):
        super().__init__(ActionType.POWERBOX_HARD_RESTART, source)


class PowerboxBeanAction(Action):
    """Run one BEAN transceiver bench op on the powerbox (fw >= 2.2.3):
    ``op`` in status|tx|pulse|loop|square, ``params`` the validated optional
    fields (v, ms, us, n, hz; see io.powerbox.BEAN_OPS). The result lands in
    PowerboxState.bean via SetPowerboxBeanAction."""
    def __init__(self, op: str, params: Optional[dict] = None,
                 source: ActionSource = ActionSource.UI):
        super().__init__(ActionType.POWERBOX_BEAN, source)
        self.op = op
        self.params = dict(params or {})


class PowerboxAccSimAction(Action):
    """BENCH ONLY: override the powerbox ACC input (fw >= 2.2.5). ``on`` True /
    False simulates key-on / key-off; None clears the override. The firmware
    clears it on boot and after 30 min."""
    def __init__(self, on: Optional[bool], source: ActionSource = ActionSource.UI):
        super().__init__(ActionType.POWERBOX_ACC_SIM, source)
        self.on = None if on is None else bool(on)


class SetPowerboxBeanAction(Action):
    """Mirror the firmware's last ``{"ack":"bean",...}`` reply (or a BEAN /
    BEAN_ARGS error as ``{"error": code, "detail": ...}``) into
    PowerboxState.bean."""
    def __init__(self, result: dict, source: ActionSource = ActionSource.GATEWAY):
        super().__init__(ActionType.SET_POWERBOX_BEAN, source)
        self.result = dict(result)


class PowerboxBeanRxAction(Action):
    """BEAN receiver control on the powerbox (fw >= 2.3.0): ``on`` True/False
    starts/stops it, ``op`` "stats" asks for counters now, ``raw`` N dumps
    the next N raw run lengths. Exactly one of them is set."""
    def __init__(self, on: Optional[bool] = None, op: Optional[str] = None,
                 raw: Optional[int] = None, source: ActionSource = ActionSource.UI):
        super().__init__(ActionType.POWERBOX_BEAN_RX, source)
        self.on = on
        self.op = op
        self.raw = raw


class PowerboxBeanTxEnableAction(Action):
    """BENCH ONLY: arm (60 s, firmware-side expiry) or disarm the powerbox
    BEAN TX guard that every TX-driving ``bean`` op needs (fw >= 2.3.0)."""
    def __init__(self, on: bool, source: ActionSource = ActionSource.UI):
        super().__init__(ActionType.POWERBOX_BEAN_TX_ENABLE, source)
        self.on = bool(on)


class PowerboxBeanTxAction(Action):
    """One BEAN transmitter op on the powerbox (fw >= 2.4.0): ``op`` in
    status|edge|allow|bench|sp|send with the validated fields
    (io.powerbox.validate_bean_tx_params). The firmware decides (arming,
    frames-allowed flag, edge test, block list, budgets); its reply lands in
    PowerboxState.bean_tx via SetPowerboxBeanTxAction."""
    def __init__(self, op: str, params: Optional[dict] = None,
                 source: ActionSource = ActionSource.UI):
        super().__init__(ActionType.POWERBOX_BEAN_TX, source)
        self.op = op
        self.params = dict(params or {})


class SetPowerboxBeanTxAction(Action):
    """Mirror the firmware's ``{"ack":"bean_tx","op":..,"ok":..,...}`` reply
    into PowerboxState.bean_tx."""
    def __init__(self, result: dict, source: ActionSource = ActionSource.GATEWAY):
        super().__init__(ActionType.SET_POWERBOX_BEAN_TX, source)
        self.result = dict(result)


class PowerboxBeanWakeAction(Action):
    """Wake the sleeping Toyota BEAN body bus (fw >= 2.4.0). Fires the guarded
    transmitter sequence (arm -> edge -> allow -> send the safe allow-listed
    test frame FE:48 with wake=1); the single valid frame triggers the network
    management wake cascade. Only ever sends FE:48 (never a bench frame); the
    60 s arm window is left to auto-expire. ``retries`` 0..3 resends if the
    first (bus-waking) frame is not ACKed. Replies land in PowerboxState.bean_tx
    as for any send; freshly woken frames then arrive on GET /api/v1/bean/frames."""
    def __init__(self, retries: int = 2, source: ActionSource = ActionSource.UI):
        super().__init__(ActionType.POWERBOX_BEAN_WAKE, source)
        self.retries = max(0, min(3, int(retries)))


class SetBeanRxAction(Action):
    """One powerbox BEAN line (device 203) or a ``bean_rx`` ack: ``frames``
    = frame dicts (comm.bean.frame_from_wire), ``stats`` = firmware counters,
    ``ack`` = {"on":..,"mode":..} from a bean_rx command, ``error`` = an
    ERROR BEAN_RX detail. ``recv_ts`` = time.time() of receipt."""
    def __init__(self, frames=None, stats=None, ack=None, error=None,
                 recv_ts: float = 0.0, raw=None,
                 source: ActionSource = ActionSource.GATEWAY):
        super().__init__(ActionType.SET_BEAN_RX, source)
        self.frames = list(frames or [])
        self.stats = stats
        self.ack = ack
        self.error = error
        self.recv_ts = recv_ts
        self.raw = raw


class SetPassiveSignalsAction(Action):
    """Values heard passively (BEAN body bus, CAN gateway copies) that have
    no dedicated action: ``vehicle`` / ``climate`` / ``dynamics`` /
    ``provisional`` map field names to values (None is a value: "unknown").

    Only the fields listed in :data:`PASSIVE_SIGNAL_FIELDS` are applied; the
    ``provisional`` group lands in ``bean.provisional`` (PROBABLE decodes)."""
    def __init__(self, vehicle: Optional[dict] = None, climate: Optional[dict] = None,
                 dynamics: Optional[dict] = None, provisional: Optional[dict] = None,
                 source: ActionSource = ActionSource.GATEWAY):
        super().__init__(ActionType.SET_PASSIVE_SIGNALS, source)
        self.vehicle = dict(vehicle or {})
        self.climate = dict(climate or {})
        self.dynamics = dict(dynamics or {})
        self.provisional = dict(provisional or {})


#: Fields :class:`SetPassiveSignalsAction` may write, per state group.
PASSIVE_SIGNAL_FIELDS = {
    "vehicle": frozenset({
        "acc_on", "ig_on", "display_speed_kmh", "brake_switch", "ice_stopped",
        "meter_trip_km", "meter_consumption_l100km", "meter_consumption_stopped",
        "meter_avg_consumption_l100km", "key_out_warning", "key_out_beep", "cruise_raw_62c8", "cruise_raw_changes",
        # broadcast CAN (io.dynamics_ingest)
        "accelerator_pressed", "moving", "ice_power_request_kw", "distance_total_km",
        "distance_source", "odometer_km",
        # doors (BEAN FE:B6 / CAN 0x5B6; back door: FE:83 opener pulse)
        "doors_locked", "driver_door_open", "passenger_door_open", "rear_door_open",
        "back_door_open",
        # turn signals (io.turn_signal; no bus source on this car)
        "turn_signal", "turn_lamp_left", "turn_lamp_right", "turn_signal_source",
    }),
    "climate": frozenset({
        "compressor_target_rpm", "compressor_rpm", "compressor_running", "ac_switch_on",
        "inside_temp",
    }),
    "dynamics": frozenset({
        "soc_bars",
        # broadcast CAN 0x022 / 0x023 (io.dynamics_ingest)
        "yaw_rate_dps", "yaw_rate_raw", "yaw_rate_raw_2", "yaw_offsets",
        "longitudinal_accel_ms2", "lateral_accel_ms2", "lateral_accel_raw", "longitudinal_accel_raw",
    }),
    "provisional": frozenset({
        "ac_engine_heat_request", "cabin_temp_raw", "avg_consumption_l100km", "hv_ready",
        "p_locked", "out_of_p", "p_ecu_on", "power_off_handshake", "hv_bus_voltage_v",
    }),
}


class BeanCaptureAction(Action):
    """Start (``on`` True, optional ``name``) or stop the BEAN capture log
    (backend.bean_monitor: one JSON line per frame, rotated at 20 MB)."""
    def __init__(self, on: bool, name: str = "", source: ActionSource = ActionSource.UI):
        super().__init__(ActionType.BEAN_CAPTURE, source)
        self.on = bool(on)
        self.name = name


class BeanMarkAction(Action):
    """Write a timestamped event line ("driver door opened") into the BEAN
    capture log (and the monitor's mark list)."""
    def __init__(self, text: str, source: ActionSource = ActionSource.UI):
        super().__init__(ActionType.BEAN_MARK, source)
        self.text = text


class SetBeanCaptureAction(Action):
    """Mirror of the capture log status into ``bean.capture``."""
    def __init__(self, status: dict, source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SET_BEAN_CAPTURE, source)
        self.status = dict(status)


class InputEventAction(Action):
    """A discrete human-interface event from any surface (MFD frontend
    touch/keys, steering-wheel buttons via AVC, or a future force-feedback
    satellite's controls).

    Not reduced into state — it flows through middleware/rules: the backend
    re-broadcasts it as an ``input`` event to every connected client (websocket
    + ZMQ) and rules can react (e.g. enqueue a haptic-feedback command to a
    satellite via EnqueueSatelliteCommandAction).
    """
    def __init__(self, device: str, event: str, value=None,
                 source: ActionSource = ActionSource.UI):
        super().__init__(ActionType.INPUT_EVENT, source)
        self.device = device
        self.event = event
        self.value = value


class SetGatewayUsbPowerAction(Action):
    """Toggle gateway USB power (powerbox relay ch3 = the CAN hub carrying the
    gateway AND the comma.ai panda, via RelayPortPower)."""
    def __init__(self, on: bool, source: ActionSource = ActionSource.UI):
        super().__init__(ActionType.SET_GATEWAY_USB_POWER, source)
        self.on = on


class SetMfdStatusAction(Action):
    """Mirror the MFD video-board power manager status (backend.mfd_power).

    ``state`` is the manager phase (off/booting/on/grace/shutting_down/...),
    ``usb_power`` the last commanded hub-port power, ``reachable`` the ping
    result. Observability only — the manager itself is the source of truth.
    """
    def __init__(
        self,
        state: str,
        usb_power: "Optional[bool]" = None,
        reachable: "Optional[bool]" = None,
        state_since: "Optional[float]" = None,
        last_ok_ping: "Optional[float]" = None,
        power_cycles: "Optional[int]" = None,
        last_boot_s: "Optional[float]" = None,
        source: ActionSource = ActionSource.INTERNAL,
    ):
        super().__init__(ActionType.SET_MFD_STATUS, source)
        self.state = state
        self.usb_power = usb_power
        self.reachable = reachable
        self.state_since = state_since
        self.last_ok_ping = last_ok_ping
        self.power_cycles = power_cycles
        self.last_boot_s = last_boot_s


class SetFanOverrideAction(Action):
    """Manually override the chassis fan speed.

    ``pct`` in 0..100 pins the fan to that speed regardless of temperature;
    ``pct=None`` clears the override and returns the fan to automatic control.
    (The PWM frequency is fixed in the firmware since 2.0: 25 kHz, 4-wire fan.)
    """
    def __init__(self, pct: Optional[float], source: ActionSource = ActionSource.UI):
        super().__init__(ActionType.SET_FAN_OVERRIDE, source)
        self.pct = pct


class MfdHoldAction(Action):
    """Operator hold for the MFD video board: ``on`` keeps the board powered
    with the key off (tests, measurements), exactly as ACC would; off returns
    it to the normal policy (grace, then clean shutdown). The backend drops
    the hold by itself after 30 min. Not reduced into state."""
    def __init__(self, on: bool, source: ActionSource = ActionSource.UI):
        super().__init__(ActionType.MFD_HOLD, source)
        self.on = bool(on)


class RoadsenseModeAction(Action):
    """Operator mode for the roadsense stack manager: ``auto`` (follow ACC),
    ``on`` (keep the stack up with the key off, bench work) or ``off`` (keep it
    down). Not reduced into state; the backend applies it to the manager, whose
    status comes back through :class:`SetRoadsenseStateAction`."""
    def __init__(self, mode: str, source: ActionSource = ActionSource.UI):
        super().__init__(ActionType.ROADSENSE_MODE, source)
        self.mode = mode


class Poco2ModeAction(Action):
    """Operator mode for the secondary POCO power manager: ``auto`` (follow
    ACC), ``on`` (keep it running) or ``off`` (shut it down and keep it off).
    Not reduced into state; the manager's status comes back through
    :class:`SetPoco2StateAction`."""
    def __init__(self, mode: str, source: ActionSource = ActionSource.UI):
        super().__init__(ActionType.POCO2_MODE, source)
        self.mode = mode


class Poco2RestartAction(Action):
    """Restart the secondary POCO: cleanly over SSH, or with ``force`` through
    a 12 s power-button hold (hung phone)."""
    def __init__(self, force: bool = False, source: ActionSource = ActionSource.UI):
        super().__init__(ActionType.POCO2_RESTART, source)
        self.force = bool(force)


class SetPoco2StateAction(Action):
    """Partial update of :class:`Poco2State` (backend.poco2_power status
    mirror; only the given fields change)."""
    def __init__(self, source: ActionSource = ActionSource.INTERNAL, **fields):
        super().__init__(ActionType.SET_POCO2_STATE, source)
        self.fields = fields


class SetHostStatsAction(Action):
    """Partial update of :class:`HostsState` (``poco``, ``poco2``, ``thermal``)."""
    def __init__(self, source: ActionSource = ActionSource.INTERNAL, **fields):
        super().__init__(ActionType.SET_HOST_STATS, source)
        self.fields = fields


class RoadsenseRestartAction(Action):
    """Restart ``roadsense.target`` (only acted on while the stack runs)."""
    def __init__(self, source: ActionSource = ActionSource.UI):
        super().__init__(ActionType.ROADSENSE_RESTART, source)


class SetRoadsenseStateAction(Action):
    """Partial update of :class:`RoadsenseState` (backend.roadsense_power
    status mirror; only the given fields change)."""
    def __init__(self, source: ActionSource = ActionSource.INTERNAL, **fields):
        super().__init__(ActionType.SET_ROADSENSE_STATE, source)
        self.fields = fields


# ─────────────────────────────────────────────────────────────────────────────
# RS485 satellite power management + twin actions
# ─────────────────────────────────────────────────────────────────────────────

class SatellitePowerHoldAction(Action):
    """Acquire (``acquire=True``) or release a named satellite-rail wake-lock.

    The RS485 satellite rail (relay ch5) stays powered while at least one holder is held
    (``"acc"``, ``"queue"``, ``"manual:<name>"`` …). See SatellitesState.
    """
    def __init__(self, holder: str, acquire: bool, source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SATELLITE_POWER_HOLD, source)
        self.holder = holder
        self.acquire = acquire


class SetSatellitePowerAction(Action):
    """Rule-computed desired OUT2 state (observability mirror)."""
    def __init__(self, requested: bool, source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SET_SATELLITE_POWER, source)
        self.requested = requested


class UpdateSatelliteNodeAction(Action):
    """Update one satellite twin node. ``None`` fields are left unchanged.

    ``seen=True`` refreshes ``last_seen`` and forces ``online=True`` (dispatched
    by ingress on any traffic from the device). An offline->online transition
    bumps ``boot_id`` and clears ``config_synced`` in the reducer, which the
    config-sync supervisor uses to re-push persisted options after a satellite
    restart.

    ``telemetry`` (dict) replaces the node's telemetry and stamps
    ``telemetry_ts`` (``telemetry_latch`` keys missing from it are kept from
    the previous telemetry); ``ack`` (dict) is stored as ``last_ack`` with a
    ``ts``.
    """
    def __init__(
        self,
        device_id: int,
        seen: bool = False,
        online: Optional[bool] = None,
        name: Optional[str] = None,
        fw_version: Optional[str] = None,
        config_synced: Optional[bool] = None,
        desired_config: Optional[dict] = None,
        reported_config: Optional[dict] = None,
        source: ActionSource = ActionSource.GATEWAY,
        transport: Optional[str] = None,
        address: Optional[str] = None,
        fp: Optional[str] = None,
        trusted: Optional[bool] = None,
        authenticated: Optional[bool] = None,
        linked: Optional[bool] = None,
        rssi: Optional[int] = None,
        caps: Optional[List[str]] = None,
        clear_fp: bool = False,
        telemetry: Optional[dict] = None,
        ack: Optional[dict] = None,
        telemetry_latch: Tuple[str, ...] = (),
    ):
        super().__init__(ActionType.UPDATE_SATELLITE_NODE, source)
        self.device_id = device_id
        self.seen = seen
        self.online = online
        self.name = name
        self.fw_version = fw_version
        self.config_synced = config_synced
        self.desired_config = desired_config
        self.reported_config = reported_config
        # Multi-transport fields (None = unchanged; clear_fp sets fp to None)
        self.transport = transport
        self.address = address
        self.fp = fp
        self.trusted = trusted
        self.authenticated = authenticated
        self.linked = linked
        self.rssi = rssi
        self.caps = caps
        self.clear_fp = clear_fp
        # Generic telemetry: replaces SatelliteNode.telemetry whole and stamps
        # telemetry_ts; ``ack`` becomes SatelliteNode.last_ack (+ "ts").
        self.telemetry = telemetry
        self.ack = ack
        # Keys kept from the previous telemetry when the new one lacks them.
        self.telemetry_latch = tuple(telemetry_latch or ())


class SetSatelliteQueueAction(Action):
    """Mirror one transport queue's state (depth + active job name).

    The reducer stores it under ``transports[transport]`` and recomputes the
    legacy totals ``queue_depth`` (sum) / ``active_job`` (first non-empty).
    """
    def __init__(self, depth: int, active_job: str = "", source: ActionSource = ActionSource.INTERNAL,
                 transport: str = "rs485"):
        super().__init__(ActionType.SET_SATELLITE_QUEUE, source)
        self.depth = depth
        self.active_job = active_job
        self.transport = transport


class RemoveSatelliteNodeAction(Action):
    """Drop a satellite twin node (keychain forget/revoke)."""
    def __init__(self, device_id: int, source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.REMOVE_SATELLITE_NODE, source)
        self.device_id = device_id


class SetSatelliteRegistryAction(Action):
    """Registry mirror: per-transport status, discovered devices, pairing window.

    ``transports`` maps name -> dict of SatelliteTransportInfo fields (queue
    fields are owned by SetSatelliteQueueAction and preserved); ``discovered``
    is a list of SatelliteDiscovered field dicts; ``pairing`` a dict of
    SatellitePairing fields. ``None`` leaves that part unchanged.
    """
    def __init__(self, transports: Optional[dict] = None, discovered: Optional[list] = None,
                 pairing: Optional[dict] = None, source: ActionSource = ActionSource.INTERNAL,
                 last_command: Optional[dict] = None):
        super().__init__(ActionType.SET_SATELLITE_REGISTRY, source)
        self.transports = transports
        self.discovered = discovered
        self.pairing = pairing
        self.last_command = last_command


class SatelliteRegistryCommandAction(Action):
    """Operator command for the SatelliteRegistry (REST ``satellite_discover``,
    ``satellite_pair_open``, ``satellite_enrol``, ``satellite_forget``,
    ``satellite_revoke``). Routed by the backend middleware; no state change.

    ``op`` is one of :attr:`OPS`; ``params`` the validated command parameters.
    """
    OPS = ("discover", "pair_open", "enrol", "forget", "revoke")

    def __init__(self, op: str, params: Optional[dict] = None, source: ActionSource = ActionSource.UI):
        super().__init__(ActionType.SATELLITE_REGISTRY_COMMAND, source)
        self.op = op
        self.params = dict(params or {})


class EnqueueSatelliteCommandAction(Action):
    """Submit a raw command job to the satellite job queue.

    Routed by the backend middleware to the SatelliteJobQueue: the queue
    acquires the OUT2 power hold, waits for the target satellite to come
    online, sends ``payload`` to ``device_id`` and releases the hold after the
    linger window. Does not mutate state itself.
    """
    def __init__(
        self,
        device_id: int,
        payload: dict,
        priority: int = 50,
        name: str = "",
        source: ActionSource = ActionSource.UI,
    ):
        super().__init__(ActionType.ENQUEUE_SATELLITE_COMMAND, source)
        self.device_id = device_id
        self.payload = payload
        self.priority = priority
        self.name = name or f"cmd:{device_id}"


# ─────────────────────────────────────────────────────────────────────────────
# AVC-LAN (gateway fw 3.x, captures/2026-10-07/AVC_MAP.md)
# ─────────────────────────────────────────────────────────────────────────────

class SetAvcClimateAction(Action):
    """Climate ECU status / setpoint decoded from AVC-LAN.

    Every field is optional; ``None`` leaves the state untouched. The setpoint
    is stored unclamped (AVC NN codes, 0.5 °C steps).
    """
    def __init__(self, *, target_temp: Optional[float] = None,
                 fan_speed: Optional[int] = None, ac_on: Optional[bool] = None,
                 auto_mode: Optional[bool] = None, recirculation: Optional[bool] = None,
                 fresh_air: Optional[bool] = None, defrost: Optional[bool] = None,
                 rear_defogger: Optional[bool] = None, air_direction: Optional[str] = None,
                 system_on: Optional[bool] = None,
                 status_source: str = "avc",
                 source: ActionSource = ActionSource.GATEWAY):
        super().__init__(ActionType.SET_AVC_CLIMATE, source)
        self.status_source = status_source
        self.target_temp = target_temp
        self.fan_speed = fan_speed
        self.ac_on = ac_on
        self.auto_mode = auto_mode
        self.recirculation = recirculation
        self.fresh_air = fresh_air
        self.defrost = defrost
        self.rear_defogger = rear_defogger
        self.air_direction = air_direction
        self.system_on = system_on


class SetAvcBatteryInfoAction(Action):
    """Battery bars + EV mode from AVC ``E4 5F B8`` (provisional row of
    AVC_MAP.md, user-confirmed live on the 2026-10-07 drive home)."""
    def __init__(self, bars: int, ev_mode: bool, ev_cancelled: bool,
                 source: ActionSource = ActionSource.GATEWAY):
        super().__init__(ActionType.SET_AVC_BATTERY_INFO, source)
        self.bars = bars
        self.ev_mode = ev_mode
        self.ev_cancelled = ev_cancelled


class SetAvcStateAction(Action):
    """Partial update of :class:`AvcState` (only the given fields change)."""
    def __init__(self, source: ActionSource = ActionSource.GATEWAY, **fields):
        super().__init__(ActionType.SET_AVC_STATE, source)
        self.fields = fields


class SetVisionStateAction(Action):
    """Partial update of :class:`VisionState` (only the given fields change)."""
    def __init__(self, source: ActionSource = ActionSource.INTERNAL, **fields):
        super().__init__(ActionType.SET_VISION_STATE, source)
        self.fields = fields


class ClimateButtonAction(Action):
    """Request ``count`` presses of a climate touch button on the AVC-LAN
    (names: comm.avc.CLIMATE_BUTTONS). Not reduced into state; the backend's
    climate remote sends press + release frames through the gateway."""
    def __init__(self, button: str, count: int = 1,
                 source: ActionSource = ActionSource.UI):
        super().__init__(ActionType.CLIMATE_BUTTON, source)
        self.button = button
        self.count = count


class HeadunitCommandAction(Action):
    """Audio command for the Android head unit (backend.headunit, over adb):
    op ``volume`` {level | delta}, ``mute`` {on: true|false|"toggle"},
    ``media`` {key: play_pause|next|prev}, ``alert`` {tone, say, lang, gain,
    sound, id}, ``alert_stop``. Not reduced into state."""
    OPS = ("volume", "mute", "media", "alert", "alert_stop")

    def __init__(self, op: str, params: Optional[Dict[str, Any]] = None,
                 source: ActionSource = ActionSource.UI):
        super().__init__(ActionType.HEADUNIT_COMMAND, source)
        if op not in self.OPS:
            raise ValueError("head unit op must be one of %s" % (self.OPS,))
        self.op = op
        self.params = dict(params or {})


class SetHeadunitStateAction(Action):
    """Mirror of the head unit status into ``AppState.headunit`` (and its
    volume / mute into ``audio`` while present)."""
    def __init__(self, fields: Dict[str, Any], source: ActionSource = ActionSource.INTERNAL):
        super().__init__(ActionType.SET_HEADUNIT_STATE, source)
        self.fields = dict(fields)
