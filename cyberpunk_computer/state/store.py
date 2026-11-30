"""
Store - Central state container with subscriptions.

The Store is the single source of truth. It:
- Holds the current AppState
- Processes Actions to create new state
- Notifies subscribers of state changes
- Supports middleware for side effects
"""

import logging
import threading
from dataclasses import replace
from typing import Callable, Dict, List, Optional, Set
from enum import Enum, auto

from .app_state import (
    AppState, AudioState, ClimateState, VehicleState, 
    EnergyState, ConnectionState, GearPosition, InputState, DisplayState,
    DynamicsState, SatelliteNode, ClimateMode
)
from .chart_data import ChartDataStore
from .actions import (
    Action, ActionType, ActionSource, BatchAction,
    SetVolumeAction, SetBassAction, SetMidAction, SetTrebleAction,
    SetBalanceAction, SetFaderAction, SetMuteAction,
    SetTargetTempAction, SetFanSpeedAction, SetACAction, SetAutoModeAction,
    SetReadyModeAction, SetParkModeAction,
    SetBatterySOCAction, SetChargingStateAction,
    SetConnectionStateAction,
    SetSpeedAction, SetICECoolantTempAction, SetInverterTempAction,
    SetBatteryVoltageAction, SetBatteryCurrentAction, SetBatteryTempAction,
    SetBatteryDeltaSOCAction, SetBlockVoltagesAction,
    SetStoredDTCsAction, SetPendingDTCsAction, SetDTCScanStateAction,
    UpdateDebugInfoAction, AVCButtonPressAction, AVCTouchEventAction,
    SetPowerChartTimeBaseAction,
    SetPowerboxTelemetryAction, SetPowerboxIgnitionAction,
    SetPowerboxConnectionAction, SetPowerboxUndervoltageAction,
    RequestPowerboxShutdownAction, SetPowerboxPowerModeAction,
    SatellitePowerHoldAction, SetSatellitePowerAction,
    UpdateSatelliteNodeAction, SetSatelliteQueueAction,
)

logger = logging.getLogger(__name__)


class StateSlice(Enum):
    """State slices for selective subscriptions."""
    AUDIO = auto()
    CLIMATE = auto()
    VEHICLE = auto()
    ENERGY = auto()
    CONNECTION = auto()
    DEBUG = auto()
    INPUT = auto()  # AVC button/touch input events
    DISPLAY = auto()  # Display settings (power chart time base, etc.)
    DYNAMICS = auto()  # Vehicle dynamics (steering, accel, wheel pulses, etc.)
    VFD_SATELLITE = auto()  # VFD satellite display state (device 110)
    DIAGNOSTICS = auto()  # OBD-II DTC diagnostics
    POWERBOX = auto()  # Powerbox: ignition (ACC/BATT) + INA219 telemetry (devices 200-202)
    SATELLITES = auto()  # RS485 satellites: OUT2 power wake-locks + per-node twin (devices 100+)
    AVC = auto()  # AVC-LAN link/display state (screen, lights, touch, nav emulation)
    VISION = auto()  # dashcam vision: auto-light recommendation (io/dashcam_ingest.py)
    ROADSENSE = auto()  # roadsense perception stack on this computer (backend.roadsense_power)
    POCO2 = auto()  # secondary POCO power manager (backend.poco2_power)
    HOSTS = auto()  # host statistics of both POCOs + shared fan decision
    BEAN = auto()  # BEAN body bus: message table, known values, capture status (device 203)
    HEADUNIT = auto()  # Android head unit over adb: presence, volume, mute (backend.headunit)
    FUEL_LOG = auto()  # fuelling log: entries + figures (fuel_log.service)
    ALL = auto()


# Type aliases
Subscriber = Callable[[AppState], None]
Middleware = Callable[[Action, "Store"], None]


class Store:
    """
    Central state store.
    
    Usage:
        store = Store()
        
        # Subscribe to changes
        store.subscribe(StateSlice.AUDIO, on_audio_change)
        
        # Dispatch actions
        store.dispatch(SetVolumeAction(50, source=ActionSource.UI))
        
        # Add middleware for side effects
        store.add_middleware(gateway_middleware)
        
        # Enable verbose logging for debugging
        store.verbose = True
    """
    
    def __init__(self, initial_state: Optional[AppState] = None, verbose: bool = False):
        """
        Initialize store with optional initial state.
        
        Args:
            initial_state: Starting state (defaults to AppState())
            verbose: If True, log all state changes to console
        """
        self._state = initial_state or AppState()
        self._subscribers: Dict[StateSlice, List[Subscriber]] = {
            slice_: [] for slice_ in StateSlice
        }
        self._middleware: List[Middleware] = []
        self._dispatching = False
        self._pending_actions: List[Action] = []
        # Dispatch lock. The engine thread is the main dispatcher; the panda
        # CAN reader (io.panda_can -> ingress.ingest_broadcast_can) dispatches
        # broadcast frames from its own thread for latency. Re-entrant so
        # middleware/subscribers may dispatch (queued via _dispatching as
        # before); another thread simply waits for the current dispatch,
        # including its queued follow-ups, to finish.
        self._lock = threading.RLock()
        self._verbose = verbose
        self._replay_speed: float = 1.0
        
        # Mutable time-series store for chart data (fed by ChartDataRule)
        self.chart_data = ChartDataStore()
    
    @property
    def verbose(self) -> bool:
        """Get verbose logging mode."""
        return self._verbose
    
    @verbose.setter
    def verbose(self, value: bool) -> None:
        """Set verbose logging mode."""
        self._verbose = value

    @property
    def replay_speed(self) -> float:
        """Playback speed multiplier (1.0 = realtime, 10.0 = fast-forward)."""
        return self._replay_speed

    @replay_speed.setter
    def replay_speed(self, value: float) -> None:
        """Set playback speed multiplier."""
        self._replay_speed = max(0.1, value)

    @property
    def state(self) -> AppState:
        """Get current state (read-only)."""
        return self._state
    
    def subscribe(
        self, 
        slice_: StateSlice, 
        callback: Subscriber
    ) -> Callable[[], None]:
        """
        Subscribe to state changes.
        
        Args:
            slice_: Which part of state to watch
            callback: Function called with new state
            
        Returns:
            Unsubscribe function
        """
        self._subscribers[slice_].append(callback)
        
        def unsubscribe():
            if callback in self._subscribers[slice_]:
                self._subscribers[slice_].remove(callback)
        
        return unsubscribe
    
    def add_middleware(self, middleware: Middleware) -> None:
        """
        Add middleware for side effects.
        
        Middleware is called AFTER state is updated.
        Use for: sending commands to Gateway, logging, etc.
        
        Args:
            middleware: Function(action, store) called after dispatch
        """
        self._middleware.append(middleware)
    
    def dispatch(self, action: Action) -> None:
        """
        Dispatch an action to update state.
        
        Args:
            action: Action describing the state change
        """
        with self._lock:
            self._dispatch_locked(action)

    def _dispatch_locked(self, action: Action) -> None:
        if self._dispatching:
            # Queue action if we're already dispatching
            self._pending_actions.append(action)
            return
        
        self._dispatching = True
        old_state = self._state
        
        try:
            # Handle batch actions
            if isinstance(action, BatchAction):
                affected_slices: Set[StateSlice] = set()
                for sub_action in action.actions:
                    slices = self._reduce(sub_action)
                    affected_slices.update(slices)
                    if self._verbose:
                        self._log_state_change(sub_action, old_state, self._state)
                        old_state = self._state
                self._notify(affected_slices)
            else:
                affected_slices = self._reduce(action)
                if self._verbose and affected_slices:
                    self._log_state_change(action, old_state, self._state)
                self._notify(affected_slices)
            
            # Run middleware
            for middleware in self._middleware:
                try:
                    middleware(action, self)
                except Exception as e:
                    logger.error(f"Middleware error: {e}")
                    
        finally:
            self._dispatching = False
            
            # Process any queued actions
            while self._pending_actions:
                pending = self._pending_actions.pop(0)
                self._dispatch_locked(pending)
    
    def _reduce(self, action: Action) -> Set[StateSlice]:
        """
        Apply action to state, return affected slices.
        
        Args:
            action: Action to process
            
        Returns:
            Set of affected state slices
        """
        affected: Set[StateSlice] = set()
        
        # Audio reducers
        if action.type == ActionType.SET_VOLUME:
            a = action  # type: SetVolumeAction
            self._state = replace(
                self._state,
                audio=self._state.audio.with_volume(a.volume)
            )
            affected.add(StateSlice.AUDIO)
            
        elif action.type == ActionType.SET_BASS:
            a = action  # type: SetBassAction
            self._state = replace(
                self._state,
                audio=self._state.audio.with_bass(a.bass)
            )
            affected.add(StateSlice.AUDIO)
            
        elif action.type == ActionType.SET_MID:
            a = action  # type: SetMidAction
            self._state = replace(
                self._state,
                audio=self._state.audio.with_mid(a.mid)
            )
            affected.add(StateSlice.AUDIO)
            
        elif action.type == ActionType.SET_TREBLE:
            a = action  # type: SetTrebleAction
            self._state = replace(
                self._state,
                audio=self._state.audio.with_treble(a.treble)
            )
            affected.add(StateSlice.AUDIO)
            
        elif action.type == ActionType.SET_BALANCE:
            a = action  # type: SetBalanceAction
            self._state = replace(
                self._state,
                audio=self._state.audio.with_balance(a.balance)
            )
            affected.add(StateSlice.AUDIO)
            
        elif action.type == ActionType.SET_FADER:
            a = action  # type: SetFaderAction
            self._state = replace(
                self._state,
                audio=self._state.audio.with_fader(a.fader)
            )
            affected.add(StateSlice.AUDIO)
            
        elif action.type == ActionType.SET_MUTE:
            a = action  # type: SetMuteAction
            self._state = replace(
                self._state,
                audio=replace(self._state.audio, muted=a.muted)
            )
            affected.add(StateSlice.AUDIO)
            
        # Climate reducers
        elif action.type == ActionType.SET_TARGET_TEMP:
            a = action  # type: SetTargetTempAction
            self._state = replace(
                self._state,
                climate=self._state.climate.with_target_temp(a.temp)
            )
            affected.add(StateSlice.CLIMATE)
            
        elif action.type == ActionType.SET_FAN_SPEED:
            a = action  # type: SetFanSpeedAction
            self._state = replace(
                self._state,
                climate=self._state.climate.with_fan_speed(a.speed)
            )
            affected.add(StateSlice.CLIMATE)
            
        elif action.type == ActionType.SET_AC:
            a = action  # type: SetACAction
            self._state = replace(
                self._state,
                climate=replace(self._state.climate, ac_on=a.ac_on)
            )
            affected.add(StateSlice.CLIMATE)
            
        elif action.type == ActionType.SET_AUTO_MODE:
            a = action  # type: SetAutoModeAction
            self._state = replace(
                self._state,
                climate=replace(self._state.climate, auto_mode=a.auto_mode)
            )
            affected.add(StateSlice.CLIMATE)
            
        elif action.type == ActionType.SET_OUTSIDE_TEMP:
            from .actions import SetOutsideTempAction
            a = action  # type: SetOutsideTempAction
            self._state = replace(self._state,
                                  climate=replace(self._state.climate, outside_temp=a.temp))
            affected.add(StateSlice.CLIMATE)

        elif action.type == ActionType.SET_AVC_CLIMATE:
            a = action
            c = self._state.climate
            changes = {}
            for name in ("target_temp", "fan_speed", "ac_on", "auto_mode", "recirculation",
                         "fresh_air", "defrost", "rear_defogger", "air_direction", "system_on"):
                v = getattr(a, name)
                if v is not None:
                    changes[name] = v
            sys_on = changes.get("system_on", c.system_on)
            auto = changes.get("auto_mode", c.auto_mode)
            defrost = changes.get("defrost", c.defrost)
            if sys_on is False:
                changes["mode"] = ClimateMode.OFF
            elif sys_on:
                changes["mode"] = (ClimateMode.AUTO if auto else
                                   ClimateMode.DEFROST if defrost else ClimateMode.MANUAL)
            changes["status_source"] = getattr(a, "status_source", "avc") or "avc"
            new_c = replace(c, **changes)
            if new_c != c:
                self._state = replace(self._state, climate=new_c)
                affected.add(StateSlice.CLIMATE)

        elif action.type == ActionType.SET_AVC_BATTERY_INFO:
            a = action
            dyn = replace(self._state.dynamics, soc_bars=a.bars, ev_mode_active=a.ev_mode)
            veh = replace(self._state.vehicle, ev_mode=a.ev_mode)
            avc = replace(self._state.avc, battery_bars=a.bars, ev_cancelled=a.ev_cancelled)
            if dyn != self._state.dynamics:
                affected.add(StateSlice.DYNAMICS)
            if veh != self._state.vehicle:
                affected.add(StateSlice.VEHICLE)
            if avc != self._state.avc:
                affected.add(StateSlice.AVC)
            self._state = replace(self._state, dynamics=dyn, vehicle=veh, avc=avc)

        elif action.type == ActionType.SET_AVC_STATE:
            a = action
            new_avc = replace(self._state.avc, **a.fields)
            if new_avc != self._state.avc:
                self._state = replace(self._state, avc=new_avc)
                affected.add(StateSlice.AVC)

        elif action.type == ActionType.SET_VISION_STATE:
            new_vision = replace(self._state.vision, **action.fields)
            if new_vision != self._state.vision:
                self._state = replace(self._state, vision=new_vision)
                affected.add(StateSlice.VISION)
            
        # Vehicle reducers
        elif action.type == ActionType.SET_READY_MODE:
            a = action  # type: SetReadyModeAction
            self._state = replace(
                self._state,
                vehicle=replace(self._state.vehicle, ready_mode=a.ready)
            )
            affected.add(StateSlice.VEHICLE)
            
        elif action.type == ActionType.SET_PARK_MODE:
            a = action  # type: SetParkModeAction
            gear = GearPosition.PARK if a.parked else GearPosition.DRIVE
            self._state = replace(
                self._state,
                vehicle=replace(self._state.vehicle, gear=gear)
            )
            affected.add(StateSlice.VEHICLE)
            
        elif action.type == ActionType.SET_GEAR:
            a = action  # type: SetGearAction
            self._state = replace(
                self._state,
                vehicle=replace(self._state.vehicle, gear=a.gear)
            )
            affected.add(StateSlice.VEHICLE)
        
        elif action.type == ActionType.SET_SPEED:
            # Real (physical) speed; speed_kmh is its legacy mirror.
            speed = action.speed_kmh
            self._state = replace(
                self._state,
                vehicle=replace(self._state.vehicle, real_speed_kmh=speed, speed_kmh=speed)
            )
            affected.add(StateSlice.VEHICLE)

        elif action.type == ActionType.SET_PASSIVE_SIGNALS:
            from .actions import PASSIVE_SIGNAL_FIELDS
            groups = (("vehicle", "vehicle", StateSlice.VEHICLE),
                      ("climate", "climate", StateSlice.CLIMATE),
                      ("dynamics", "dynamics", StateSlice.DYNAMICS))
            for attr, slice_name, sl in groups:
                upd = {k: v for k, v in getattr(action, attr).items()
                       if k in PASSIVE_SIGNAL_FIELDS[attr]}
                if upd:
                    old = getattr(self._state, slice_name)
                    new = replace(old, **upd)
                    if new != old:
                        self._state = replace(self._state, **{slice_name: new})
                        affected.add(sl)
            upd = {k: v for k, v in action.provisional.items()
                   if k in PASSIVE_SIGNAL_FIELDS["provisional"]}
            if upd:
                bean = self._state.bean
                prov = replace(bean.provisional, **upd)
                if prov != bean.provisional:
                    self._state = replace(self._state, bean=replace(bean, provisional=prov))
                    affected.add(StateSlice.BEAN)
        
        elif action.type == ActionType.SET_RPM:
            self._state = replace(
                self._state,
                vehicle=replace(self._state.vehicle, rpm=action.rpm)
            )
            affected.add(StateSlice.VEHICLE)
        
        elif action.type == ActionType.SET_ICE_RUNNING:
            self._state = replace(
                self._state,
                vehicle=replace(self._state.vehicle, ice_running=action.running,
                                engine_running_source=getattr(action, "origin", None))
            )
            affected.add(StateSlice.VEHICLE)
        
        elif action.type == ActionType.SET_ICE_COOLANT_TEMP:
            self._state = replace(
                self._state,
                vehicle=replace(self._state.vehicle, ice_coolant_temp=action.temp)
            )
            affected.add(StateSlice.VEHICLE)
        
        elif action.type == ActionType.SET_INVERTER_TEMP:
            self._state = replace(
                self._state,
                vehicle=replace(self._state.vehicle, inverter_temp=action.temp)
            )
            affected.add(StateSlice.VEHICLE)

        elif action.type == ActionType.SET_HYBRID_TEMPS:
            updates = {}
            if action.mg1_inverter_temp is not None:
                updates["mg1_inverter_temp"] = action.mg1_inverter_temp
            if action.mg2_inverter_temp is not None:
                updates["mg2_inverter_temp"] = action.mg2_inverter_temp
            if action.mg1_motor_temp is not None:
                updates["mg1_motor_temp"] = action.mg1_motor_temp
            if action.mg2_motor_temp is not None:
                updates["mg2_motor_temp"] = action.mg2_motor_temp
            if action.converter_temp is not None:
                updates["converter_temp"] = action.converter_temp
            if updates:
                self._state = replace(
                    self._state,
                    vehicle=replace(self._state.vehicle, **updates)
                )
                affected.add(StateSlice.VEHICLE)

        elif action.type == ActionType.SET_MG_RPMS:
            updates = {}
            if action.mg1_rpm is not None:
                updates["mg1_rpm"] = action.mg1_rpm
            if action.mg2_rpm is not None:
                updates["mg2_rpm"] = action.mg2_rpm
            if updates:
                self._state = replace(
                    self._state,
                    vehicle=replace(self._state.vehicle, **updates)
                )
                affected.add(StateSlice.VEHICLE)

        elif action.type == ActionType.SET_DRIVETRAIN_TORQUES:
            updates = {}
            for field_name in (
                "engine_load_percent",
                "mg2_torque", "mg1_torque",
                "regen_torque_actual", "regen_torque_request",
                "master_cylinder_torque",
                "ice_rpm_target", "ice_rpm_actual",
                "drive_condition", "shift_sensor_position",
            ):
                val = getattr(action, field_name, None)
                if val is not None:
                    updates[field_name] = val
            if updates:
                self._state = replace(
                    self._state,
                    vehicle=replace(self._state.vehicle, **updates)
                )
                affected.add(StateSlice.VEHICLE)

        elif action.type == ActionType.SET_ENGINE_DATA:
            updates = {}
            for field_name in (
                "intake_air_temp", "maf_air_flow",
                "lambda_ratio", "o2_sensor_voltage",
                "odometer_dtc_clear", "barometric_pressure",
                "aux_battery_voltage", "ambient_air_temp",
            ):
                val = getattr(action, field_name, None)
                if val is not None:
                    updates[field_name] = val
            if updates:
                self._state = replace(
                    self._state,
                    vehicle=replace(self._state.vehicle, **updates)
                )
                affected.add(StateSlice.VEHICLE)

        elif action.type == ActionType.SET_HYBRID_EXTRAS:
            updates = {}
            for field_name in (
                "aircon_power_kw", "crank_position",
                "system_relay_1", "system_relay_2", "system_relay_3",
                "engine_requests_a", "engine_requests_b",
            ):
                val = getattr(action, field_name, None)
                if val is not None:
                    updates[field_name] = val
            if updates:
                self._state = replace(
                    self._state,
                    vehicle=replace(self._state.vehicle, **updates)
                )
                affected.add(StateSlice.VEHICLE)

        elif action.type == ActionType.SET_CRUISE_CONTROL:
            updates = {}
            if action.clear:
                updates.update(cruise_active=False, cruise_set_speed=None,
                               cruise_memory_speed=None, cruise_main_switch=None,
                               cruise_drive_request=None, cruise_switch_set_coast=None,
                               cruise_switch_res_acc=None, cruise_brake_inputs=None)
            if action.cruise_main_switch is not None:
                updates["cruise_main_switch"] = action.cruise_main_switch
                if not action.cruise_main_switch:      # main off: nothing engaged or held
                    updates.update(cruise_active=False, cruise_set_speed=None,
                                   cruise_memory_speed=None)
            if action.cruise_active is not None:
                updates["cruise_active"] = action.cruise_active
                if not action.cruise_active:
                    updates["cruise_set_speed"] = None
            if action.cruise_set_speed is not None:
                updates["cruise_set_speed"] = action.cruise_set_speed or None
            if action.cruise_memory_speed is not None:
                updates["cruise_memory_speed"] = action.cruise_memory_speed or None
            if action.cruise_drive_request is not None:
                updates["cruise_drive_request"] = action.cruise_drive_request
            if action.cruise_5c8_debug is not None:
                updates["cruise_5c8_debug"] = action.cruise_5c8_debug
            for f in ("cruise_switch_set_coast", "cruise_switch_res_acc", "cruise_brake_inputs"):
                val = getattr(action, f, None)
                if val is not None:
                    updates[f] = val
            if updates:
                self._state = replace(
                    self._state,
                    vehicle=replace(self._state.vehicle, **updates)
                )
                affected.add(StateSlice.VEHICLE)

        elif action.type == ActionType.SET_THROTTLE_POSITION:
            self._state = replace(
                self._state,
                vehicle=replace(self._state.vehicle, throttle_position=action.position)
            )
            affected.add(StateSlice.VEHICLE)

        elif action.type == ActionType.SET_BRAKE_PRESSED:
            self._state = replace(
                self._state,
                vehicle=replace(self._state.vehicle, brake_pressed=action.pressure)
            )
            affected.add(StateSlice.VEHICLE)

        elif action.type == ActionType.SET_FUEL_LEVEL:
            self._state = replace(
                self._state,
                vehicle=replace(self._state.vehicle, fuel_level=action.liters)
            )
            affected.add(StateSlice.VEHICLE)

        elif action.type == ActionType.SET_LPG_LEVEL:
            self._state = replace(
                self._state,
                vehicle=replace(self._state.vehicle, lpg_level=action.liters)
            )
            affected.add(StateSlice.VEHICLE)

        elif action.type == ActionType.SET_ACTIVE_FUEL:
            from .app_state import FuelType
            fuel_type = FuelType[action.fuel_type] if action.fuel_type in FuelType.__members__ else FuelType.OFF
            self._state = replace(
                self._state,
                vehicle=replace(self._state.vehicle, active_fuel=fuel_type)
            )
            affected.add(StateSlice.VEHICLE)

        elif action.type == ActionType.SET_FUEL_FLOW:
            self._state = replace(
                self._state,
                vehicle=replace(self._state.vehicle, fuel_flow_rate=action.flow_rate)
            )
            affected.add(StateSlice.VEHICLE)

        elif action.type == ActionType.SET_INSTANT_CONSUMPTION:
            self._state = replace(
                self._state,
                vehicle=replace(
                    self._state.vehicle, 
                    instant_consumption=action.value,
                    consumption_unit=action.unit,
                    instant_consumption_source=getattr(action, "origin", None),
                    computed_consumption_l100km=getattr(action, "computed_l100km", None),
                )
            )
            affected.add(StateSlice.VEHICLE)

        elif action.type == ActionType.SET_TRIP_FUEL_CONSUMED:
            from .actions import KEEP
            upd = {"trip_fuel_consumed": action.liters}
            for attr, fld in (("drive_distance_km", "drive_distance_km"),
                              ("drive_avg_l100km", "drive_avg_consumption_l100km"),
                              ("meter_trip_fuel_l", "meter_trip_fuel_l")):
                val = getattr(action, attr, KEEP)
                if val is not KEEP:
                    upd[fld] = val
            self._state = replace(
                self._state,
                vehicle=replace(self._state.vehicle, **upd)
            )
            affected.add(StateSlice.VEHICLE)
            
        # Energy reducers
        elif action.type == ActionType.SET_BATTERY_SOC:
            a = action  # type: SetBatterySOCAction
            soc = max(0.0, min(1.0, a.soc))
            self._state = replace(
                self._state,
                energy=replace(self._state.energy, battery_soc=soc)
            )
            affected.add(StateSlice.ENERGY)
            
        elif action.type == ActionType.SET_CHARGING_STATE:
            a = action  # type: SetChargingStateAction
            self._state = replace(
                self._state,
                energy=replace(
                    self._state.energy,
                    charging=a.charging,
                    discharging=a.discharging
                )
            )
            affected.add(StateSlice.ENERGY)
        
        elif action.type == ActionType.SET_BATTERY_VOLTAGE:
            self._state = replace(
                self._state,
                energy=replace(self._state.energy, hv_battery_voltage=action.voltage)
            )
            affected.add(StateSlice.ENERGY)
        
        elif action.type == ActionType.SET_BATTERY_CURRENT:
            self._state = replace(
                self._state,
                energy=replace(self._state.energy, hv_battery_current=action.current)
            )
            affected.add(StateSlice.ENERGY)
        
        elif action.type == ActionType.SET_BATTERY_TEMP:
            self._state = replace(
                self._state,
                energy=replace(self._state.energy, battery_temp=action.temp)
            )
            affected.add(StateSlice.ENERGY)
            
        elif action.type == ActionType.SET_BATTERY_MAX_TEMP:
            self._state = replace(
                self._state,
                energy=replace(self._state.energy, battery_max_cell_temp=action.temp)
            )
            affected.add(StateSlice.ENERGY)
        
        elif action.type == ActionType.SET_BATTERY_DELTA_SOC:
            self._state = replace(
                self._state,
                energy=replace(self._state.energy, battery_delta_soc=action.delta_soc)
            )
            affected.add(StateSlice.ENERGY)

        elif action.type == ActionType.SET_BLOCK_VOLTAGES:
            self._state = replace(
                self._state,
                energy=replace(self._state.energy, block_voltages=action.voltages)
            )
            affected.add(StateSlice.ENERGY)

        elif action.type == ActionType.SET_BLOCK_RESISTANCES:
            self._state = replace(
                self._state,
                energy=replace(self._state.energy, block_resistances=action.resistances)
            )
            affected.add(StateSlice.ENERGY)

        elif action.type == ActionType.SET_BATTERY_FAN_SPEED:
            self._state = replace(
                self._state,
                energy=replace(self._state.energy, battery_fan_speed=action.fan_speed)
            )
            affected.add(StateSlice.ENERGY)

        elif action.type == ActionType.SET_ENERGY_FLOW_FLAGS:
            from .actions import SetEnergyFlowFlagsAction
            a = action # type: SetEnergyFlowFlagsAction
            changes = dict(
                flow_engine_to_wheels=a.engine_to_wheels,
                flow_battery_to_motor=a.battery_to_motor,
                flow_motor_to_battery=a.motor_to_battery,
                flow_engine_to_battery=a.engine_to_battery,
                flow_battery_to_wheels=a.battery_to_wheels,
            )
            for name in ("engine_to_mg", "mg_to_wheels", "wheels_to_mg",
                         "battery_to_mg", "mg_to_battery"):
                v = getattr(a, name, None)
                if v is not None:
                    changes["flow_" + name] = v
            if getattr(a, "origin", None):
                changes["flow_source"] = a.origin
            if getattr(a, "mg_to_battery", None) is not None:
                # MFD model (AVC): derive the battery direction + regen flags too
                changes["charging"] = bool(a.mg_to_battery)
                changes["discharging"] = bool(a.battery_to_mg)
                changes["regen_active"] = bool(a.wheels_to_mg)
            new_e = replace(self._state.energy, **changes)
            if new_e != self._state.energy:
                self._state = replace(self._state, energy=new_e)
                affected.add(StateSlice.ENERGY)
            
        # Connection reducers
        elif action.type == ActionType.SET_CONNECTION_STATE:
            a = action  # type: SetConnectionStateAction
            conn = self._state.connection
            self._state = replace(
                self._state,
                connection=replace(
                    conn,
                    connected=a.connected,
                    gateway_version=a.gateway_version or conn.gateway_version,
                    can_ready=a.can_ready if a.can_ready is not None else conn.can_ready,
                    gateway_hb=a.gateway_hb if a.gateway_hb is not None else conn.gateway_hb,
                    gateway_uptime_s=a.gateway_uptime_s if a.gateway_uptime_s is not None else conn.gateway_uptime_s,
                    last_heartbeat_time=a.last_heartbeat_time if a.last_heartbeat_time is not None else conn.last_heartbeat_time,
                    last_message_time=a.last_message_time if a.last_message_time is not None else conn.last_message_time,
                )
            )
            affected.add(StateSlice.CONNECTION)

        elif action.type == ActionType.SET_PANDA_STATE:
            conn = self._state.connection
            fields = {k: v for k, v in action.fields.items() if k.startswith("panda_") and hasattr(conn, k)}
            if fields:
                self._state = replace(self._state, connection=replace(conn, **fields))
                affected.add(StateSlice.CONNECTION)

        elif action.type == ActionType.SET_GATEWAY_USB_POWER:
            a = action  # type: SetGatewayUsbPowerAction
            from .actions import ActionSource
            conn = self._state.connection
            new_desired = a.on if a.source == ActionSource.UI else conn.gateway_usb_power_desired
            self._state = replace(
                self._state,
                connection=replace(
                    conn,
                    gateway_usb_power=a.on,
                    gateway_usb_power_desired=new_desired,
                ),
            )
            affected.add(StateSlice.CONNECTION)

        elif action.type == ActionType.SET_MFD_STATUS:
            a = action  # type: SetMfdStatusAction
            self._state = replace(
                self._state,
                connection=replace(
                    self._state.connection,
                    mfd_state=a.state,
                    mfd_usb_power=a.usb_power,
                    mfd_reachable=a.reachable,
                    mfd_state_since=getattr(a, "state_since", None),
                    mfd_last_ok_ping=getattr(a, "last_ok_ping", None),
                    mfd_power_cycles=getattr(a, "power_cycles", None) or 0,
                    mfd_last_boot_s=getattr(a, "last_boot_s", None),
                ),
            )
            affected.add(StateSlice.CONNECTION)

        elif action.type == ActionType.SET_HOST_STATS:
            new_h = replace(self._state.hosts, **action.fields)
            if new_h != self._state.hosts:
                self._state = replace(self._state, hosts=new_h)
                affected.add(StateSlice.HOSTS)

        elif action.type == ActionType.SET_POCO2_STATE:
            new_p2 = replace(self._state.poco2, **action.fields)
            if new_p2 != self._state.poco2:
                self._state = replace(self._state, poco2=new_p2)
                affected.add(StateSlice.POCO2)

        elif action.type == ActionType.SET_ROADSENSE_STATE:
            new_rs = replace(self._state.roadsense, **action.fields)
            if new_rs != self._state.roadsense:
                self._state = replace(self._state, roadsense=new_rs)
                affected.add(StateSlice.ROADSENSE)

        
        # AVC Input reducers (buttons and touch)
        elif action.type == ActionType.AVC_BUTTON_PRESS:
            import time
            a = action  # type: AVCButtonPressAction
            # Keep recent buttons history (max 5)
            recent = self._state.input.recent_buttons
            new_recent = (a.button_code,) + recent[:4]
            
            self._state = replace(
                self._state,
                input=replace(
                    self._state.input,
                    last_button_code=a.button_code,
                    last_button_name=a.button_name,
                    last_button_time=time.time(),
                    button_press_count=self._state.input.button_press_count + 1,
                    recent_buttons=new_recent
                )
            )
            affected.add(StateSlice.INPUT)
            
        elif action.type == ActionType.AVC_TOUCH_EVENT:
            import time
            a = action  # type: AVCTouchEventAction
            self._state = replace(
                self._state,
                input=replace(
                    self._state.input,
                    last_touch_x=a.x,
                    last_touch_y=a.y,
                    last_touch_type=a.touch_type,
                    last_touch_time=time.time(),
                    touch_event_count=self._state.input.touch_event_count + 1
                )
            )
            affected.add(StateSlice.INPUT)
        
        # Display reducers
        elif action.type == ActionType.SET_POWER_CHART_TIME_BASE:
            a = action  # type: SetPowerChartTimeBaseAction
            self._state = replace(
                self._state,
                display=self._state.display.with_time_base(a.time_base)
            )
            affected.add(StateSlice.DISPLAY)
        
        # Diagnostics reducers
        elif action.type == ActionType.SET_STORED_DTCS:
            import time
            self._state = replace(
                self._state,
                diagnostics=replace(
                    self._state.diagnostics,
                    stored_dtcs=action.dtcs,
                    dtc_count=len(action.dtcs),
                    mil_on=action.mil_on,
                    last_scan_time=time.time(),
                    scan_in_progress=False
                )
            )
            affected.add(StateSlice.DIAGNOSTICS)
        
        elif action.type == ActionType.SET_PENDING_DTCS:
            self._state = replace(
                self._state,
                diagnostics=replace(
                    self._state.diagnostics,
                    pending_dtcs=action.dtcs
                )
            )
            affected.add(StateSlice.DIAGNOSTICS)
        
        elif action.type == ActionType.SET_DTC_SCAN_STATE:
            self._state = replace(
                self._state,
                diagnostics=replace(
                    self._state.diagnostics,
                    scan_in_progress=action.in_progress
                )
            )
            affected.add(StateSlice.DIAGNOSTICS)

        elif action.type == ActionType.SET_DIAG_STATE:
            # All-ECU diagnostics engine results (diag.actions.SetDiagStateAction).
            self._state = replace(
                self._state,
                diagnostics=replace(self._state.diagnostics, **action.fields)
            )
            affected.add(StateSlice.DIAGNOSTICS)

        elif action.type == ActionType.SET_FUEL_LOG_STATE:
            # Fuelling log entries + figures (fuel_log.actions.SetFuelLogStateAction).
            self._state = replace(
                self._state,
                fuel_log=replace(self._state.fuel_log, **action.fields)
            )
            affected.add(StateSlice.FUEL_LOG)
        
        # Dynamics reducers
        elif action.type == ActionType.SET_STEERING_ANGLE:
            self._state = replace(
                self._state,
                dynamics=replace(
                    self._state.dynamics,
                    steering_angle=action.angle,
                    steering_angle_raw=action.angle_raw
                )
            )
            affected.add(StateSlice.DYNAMICS)
        
        elif action.type == ActionType.SET_ACCELERATION:
            kwargs = {}
            if action.lateral_raw is not None:
                kwargs["lateral_accel_raw"] = action.lateral_raw
            if action.longitudinal_raw is not None:
                kwargs["longitudinal_accel_raw"] = action.longitudinal_raw
            if kwargs:
                self._state = replace(
                    self._state,
                    dynamics=replace(self._state.dynamics, **kwargs)
                )
                affected.add(StateSlice.DYNAMICS)
        
        elif action.type == ActionType.SET_YAW_RATE:
            self._state = replace(
                self._state,
                dynamics=replace(
                    self._state.dynamics,
                    yaw_rate_raw=action.yaw_rate_raw
                )
            )
            affected.add(StateSlice.DYNAMICS)
        
        elif action.type == ActionType.SET_WHEEL_SPEED:
            kwargs = {}
            if action.front_right is not None:
                kwargs["front_right_speed"] = action.front_right
            if action.front_left is not None:
                kwargs["front_left_speed"] = action.front_left
            if action.rear_right is not None:
                kwargs["rear_right_speed"] = action.rear_right
            if action.rear_left is not None:
                kwargs["rear_left_speed"] = action.rear_left
            if kwargs:
                self._state = replace(
                    self._state,
                    dynamics=replace(self._state.dynamics, **kwargs)
                )
                affected.add(StateSlice.DYNAMICS)
        
        elif action.type == ActionType.SET_HEADLIGHT_STATUS:
            self._state = replace(
                self._state,
                dynamics=replace(
                    self._state.dynamics,
                    headlight_state=action.headlight_state,
                    parking_lights=action.parking_lights,
                    low_beam=action.low_beam,
                    high_beam=action.high_beam,
                    fog_front=action.fog_front,
                    door_open=action.door_open
                )
            )
            affected.add(StateSlice.DYNAMICS)
        
        elif action.type == ActionType.SET_SOC_BARS_EVENT:
            self._state = replace(
                self._state,
                dynamics=replace(
                    self._state.dynamics,
                    soc_bars=action.soc_bars,
                    ev_mode_active=action.ev_mode_active,
                    warning_triangle=action.warning_triangle
                )
            )
            affected.add(StateSlice.DYNAMICS)
        
        # VFD Satellite reducers
        elif action.type == ActionType.UPDATE_VFD_SATELLITE:
            from .actions import UpdateVFDSatelliteAction
            a = action  # type: UpdateVFDSatelliteAction
            
            # Build kwargs for fields that are set (not None)
            kwargs = {}
            for field_name in [
                'mg_power', 'fuel_flow', 'brake', 'speed', 'battery_soc',
                'petrol_level', 'lpg_level', 'ice_running',
                'active_fuel', 'gear', 'ready_mode',
                'time_base', 'brightness',
                'last_energy_send_time', 'last_state_send_time', 'needs_config_send'
            ]:
                value = getattr(a, field_name, None)
                if value is not None:
                    kwargs[field_name] = value
            
            if kwargs:
                self._state = replace(
                    self._state,
                    vfd_satellite=replace(self._state.vfd_satellite, **kwargs)
                )
                affected.add(StateSlice.VFD_SATELLITE)

        # Powerbox reducers (second RP2040, devices 200-202)
        elif action.type == ActionType.SET_POWERBOX_TELEMETRY:
            import time as _t
            kwargs = {"connected": True, "last_update_time": _t.time()}
            if action.voltage is not None:
                kwargs["system_voltage"] = action.voltage
            if action.current is not None:
                kwargs["current_draw_a"] = action.current
            
            pwr = action.power
            if pwr is None and action.voltage is not None and action.current is not None:
                pwr = action.voltage * action.current
            
            if pwr is not None:
                kwargs["power_draw_w"] = pwr
            if action.bmp_t is not None:
                kwargs["bmp_t"] = action.bmp_t
            if action.bmp_p is not None:
                kwargs["bmp_p"] = action.bmp_p
            if action.bmp2_t is not None:
                kwargs["bmp2_t"] = action.bmp2_t
            if action.bmp2_p is not None:
                kwargs["bmp2_p"] = action.bmp2_p
            if action.aht_t is not None:
                kwargs["aht_t"] = action.aht_t
            if action.aht_h is not None:
                kwargs["aht_h"] = action.aht_h
            if action.energy_mah is not None:
                kwargs["energy_mah"] = action.energy_mah
            self._state = replace(
                self._state,
                powerbox=replace(self._state.powerbox, **kwargs),
            )
            affected.add(StateSlice.POWERBOX)

        elif action.type == ActionType.SET_POCO_TELEMETRY:
            kwargs = {}
            if action.poco_power_w is not None:
                kwargs["poco_power_w"] = action.poco_power_w
            if action.poco_core_temp is not None:
                kwargs["poco_core_temp"] = action.poco_core_temp
            if action.poco_gpu_temp is not None:
                kwargs["poco_gpu_temp"] = action.poco_gpu_temp
            if action.poco_ema_temp is not None:
                kwargs["poco_ema_temp"] = action.poco_ema_temp
            if action.fan_duty_pct is not None:
                kwargs["fan_duty_pct"] = action.fan_duty_pct
            if kwargs:
                self._state = replace(
                    self._state,
                    powerbox=replace(self._state.powerbox, **kwargs)
                )
                affected.add(StateSlice.POWERBOX)

        elif action.type == ActionType.SET_FAN_OVERRIDE:
            # Manual fan override; pct=None clears it (back to automatic).
            self._state = replace(
                self._state,
                powerbox=replace(
                    self._state.powerbox,
                    fan_override_pct=action.pct,
                ),
            )
            affected.add(StateSlice.POWERBOX)

        elif action.type == ActionType.SET_POWERBOX_IGNITION:
            import time as _t
            self._state = replace(
                self._state,
                powerbox=replace(
                    self._state.powerbox,
                    connected=True,
                    acc_on=action.acc_on,
                    batt_present=action.batt_present,
                    last_update_time=_t.time(),
                ),
            )
            affected.add(StateSlice.POWERBOX)

        elif action.type == ActionType.SET_POWERBOX_CONNECTION:
            kwargs = {"connected": action.connected}
            if action.connected:
                import time as _t
                kwargs["last_update_time"] = _t.time()
            if getattr(action, "boot", False):
                # Genuine firmware boot banner: count it (spontaneous resets
                # become visible) and remember why it reset.
                kwargs["boot_count"] = self._state.powerbox.boot_count + 1
                kwargs["uptime_s"] = 0
                if getattr(action, "reset_cause", None) is not None:
                    kwargs["reset_cause"] = action.reset_cause
            self._state = replace(
                self._state,
                powerbox=replace(self._state.powerbox, **kwargs),
            )
            affected.add(StateSlice.POWERBOX)

        elif action.type == ActionType.SET_POWERBOX_UNDERVOLTAGE:
            self._state = replace(
                self._state,
                powerbox=replace(self._state.powerbox, undervoltage=action.undervoltage),
            )
            affected.add(StateSlice.POWERBOX)

        elif action.type == ActionType.SET_UNDERVOLTAGE_CONFIG:
            self._state = replace(
                self._state,
                powerbox=replace(
                    self._state.powerbox,
                    uv_threshold=action.threshold,
                    uv_recover=action.recover,
                ),
            )
            affected.add(StateSlice.POWERBOX)

        elif action.type == ActionType.REQUEST_POWERBOX_SHUTDOWN:
            self._state = replace(
                self._state,
                powerbox=replace(
                    self._state.powerbox,
                    shutdown_requested=True,
                    shutdown_reason=action.reason,
                ),
            )
            affected.add(StateSlice.POWERBOX)

        elif action.type == ActionType.SET_POWERBOX_POWER_MODE:
            self._state = replace(
                self._state,
                powerbox=replace(
                    self._state.powerbox,
                    power_mode=action.mode,
                ),
            )
            affected.add(StateSlice.POWERBOX)

        elif action.type == ActionType.SET_POWERBOX_POWER_STATUS:
            import time as _t
            from .app_state import RELAY_CH_RS485
            kwargs = {"connected": True, "last_update_time": _t.time()}
            if action.poco_alive is not None:
                kwargs["poco_alive"] = action.poco_alive
            if getattr(action, "poco2_alive", None) is not None:
                kwargs["poco2_alive"] = action.poco2_alive
            if action.pm_state is not None:
                kwargs["pm_state"] = action.pm_state
            if action.hb is not None:
                kwargs["powerbox_hb"] = action.hb
            if getattr(action, "fan_pct", None) is not None:
                kwargs["fan_duty_pct"] = float(action.fan_pct)
            if getattr(action, "fan_rpm", None) is not None:
                kwargs["fan_rpm"] = int(action.fan_rpm)
            if getattr(action, "acc_sim", None) is not None:
                kwargs["acc_sim"] = bool(action.acc_sim)
            for name in ("reset_cause", "uptime_s", "relay_fix_count", "relay_err_count"):
                val = getattr(action, name, None)
                if val is not None:
                    kwargs[name] = int(val)
            if getattr(action, "relays", None) is not None:
                relays = tuple(action.relays)
                kwargs["relays"] = relays
                # The RS485 satellite rail is one of the relay channels; keep
                # the semantic mirror the satellite rules/queue read. A None
                # entry (unknown) leaves the mirror unknown too.
                if len(relays) >= RELAY_CH_RS485:
                    rail = relays[RELAY_CH_RS485 - 1]
                    kwargs["rs485_power"] = None if rail is None else bool(rail)
            self._state = replace(
                self._state,
                powerbox=replace(self._state.powerbox, **kwargs),
            )
            affected.add(StateSlice.POWERBOX)

        elif action.type == ActionType.SET_POWERBOX_BEAN:
            import time as _t
            bean = dict(action.result)
            bean["ts"] = _t.time()
            self._state = replace(
                self._state,
                powerbox=replace(self._state.powerbox, bean=bean),
            )
            affected.add(StateSlice.POWERBOX)

        elif action.type == ActionType.SET_POWERBOX_BEAN_TX:
            import time as _t
            res = dict(action.result)
            res["ts"] = _t.time()
            self._state = replace(
                self._state,
                powerbox=replace(self._state.powerbox, bean_tx=res),
            )
            affected.add(StateSlice.POWERBOX)

        elif action.type == ActionType.SET_BEAN_RX:
            affected |= self._reduce_bean_rx(action)

        elif action.type == ActionType.SET_BEAN_CAPTURE:
            new_bean = replace(self._state.bean, capture=dict(action.status))
            if new_bean != self._state.bean:
                self._state = replace(self._state, bean=new_bean)
                affected.add(StateSlice.BEAN)

        elif action.type == ActionType.SET_HEADUNIT_STATE:
            from .app_state import HeadunitState as _HU
            known = {f for f in _HU.__dataclass_fields__}
            fields = {k: v for k, v in action.fields.items() if k in known}
            new_hu = replace(self._state.headunit, **fields)
            if new_hu != self._state.headunit:
                self._state = replace(self._state, headunit=new_hu)
                affected.add(StateSlice.HEADUNIT)
                if new_hu.present:
                    audio = self._state.audio
                    if new_hu.volume is not None:
                        audio = audio.with_volume(int(new_hu.volume))
                    if new_hu.muted is not None:
                        audio = replace(audio, muted=bool(new_hu.muted))
                    if audio != self._state.audio:
                        self._state = replace(self._state, audio=audio)
                        affected.add(StateSlice.AUDIO)

        elif action.type == ActionType.BEAN_MARK:
            self._state = replace(self._state, bean=replace(
                self._state.bean, last_mark=str(action.text)))
            affected.add(StateSlice.BEAN)

        elif action.type == ActionType.SATELLITE_POWER_HOLD:
            import time as _t
            holders = set(self._state.satellites.power_holders)
            if action.acquire:
                holders.add(action.holder)
            else:
                holders.discard(action.holder)
            if frozenset(holders) != self._state.satellites.power_holders:
                self._state = replace(
                    self._state,
                    satellites=replace(
                        self._state.satellites,
                        power_holders=frozenset(holders),
                        last_update_time=_t.time(),
                    ),
                )
                affected.add(StateSlice.SATELLITES)

        elif action.type == ActionType.SET_SATELLITE_POWER:
            import time as _t
            self._state = replace(
                self._state,
                satellites=replace(
                    self._state.satellites,
                    power_requested=action.requested,
                    last_update_time=_t.time(),
                ),
            )
            affected.add(StateSlice.SATELLITES)

        elif action.type == ActionType.UPDATE_SATELLITE_NODE:
            import time as _t
            now = _t.time()
            nodes = dict(self._state.satellites.nodes)
            node = nodes.get(action.device_id) or SatelliteNode(device_id=action.device_id)
            kwargs = {}
            if action.seen:
                kwargs["last_seen"] = now
                kwargs["online"] = True
            if action.online is not None:
                kwargs["online"] = action.online
            # Offline->online = the satellite (re)booted or the rail came back:
            # bump boot_id and force a config re-push.
            if kwargs.get("online") and not node.online:
                kwargs["boot_id"] = node.boot_id + 1
                kwargs["config_synced"] = False
            if action.name is not None:
                kwargs["name"] = action.name
            if action.fw_version is not None:
                kwargs["fw_version"] = action.fw_version
            if action.config_synced is not None:
                kwargs["config_synced"] = action.config_synced
            if action.desired_config is not None:
                kwargs["desired_config"] = dict(action.desired_config)
            if action.reported_config is not None:
                kwargs["reported_config"] = dict(action.reported_config)
            if action.device_id not in self._state.satellites.nodes and action.transport is None:
                # New node: transport follows the id range (ids never move).
                if 300 <= action.device_id <= 399:
                    kwargs["transport"] = "ble"
                elif 400 <= action.device_id <= 499:
                    kwargs["transport"] = "wifi"
                else:
                    # Wired RS485 node: trusted by cabling, address = id.
                    kwargs["trusted"] = True
                    kwargs["address"] = str(action.device_id)
            if action.seen and kwargs.get("transport", node.transport) == "rs485":
                kwargs["linked"] = True
            for fname in ("transport", "address", "fp", "trusted", "authenticated",
                          "linked", "rssi"):
                val = getattr(action, fname, None)
                if val is not None:
                    kwargs[fname] = val
            if getattr(action, "clear_fp", False):
                kwargs["fp"] = None
            if getattr(action, "caps", None) is not None:
                kwargs["caps"] = tuple(str(c) for c in action.caps)
            if getattr(action, "telemetry", None) is not None:
                tel = dict(action.telemetry)
                for key in getattr(action, "telemetry_latch", ()) or ():
                    if key not in tel and key in node.telemetry:
                        tel[key] = node.telemetry[key]
                kwargs["telemetry"] = tel
                kwargs["telemetry_ts"] = now
            if getattr(action, "ack", None) is not None:
                kwargs["last_ack"] = {**dict(action.ack), "ts": now}
            if "telemetry" in kwargs or "caps" in kwargs:
                # UI manifest: latched `ui` key, else by caps (docs/SATELLITES.md §8).
                from ..satellite_manifests import resolve_manifest
                tel = kwargs.get("telemetry", node.telemetry) or {}
                try:
                    kwargs["manifest"] = resolve_manifest(tel.get("ui"),
                                                          kwargs.get("caps", node.caps))
                except Exception:
                    logger.exception("Satellite %d: manifest resolution failed", action.device_id)
            nodes[action.device_id] = replace(node, **kwargs)
            self._state = replace(
                self._state,
                satellites=replace(
                    self._state.satellites, nodes=nodes, last_update_time=now,
                ),
            )
            affected.add(StateSlice.SATELLITES)

        elif action.type == ActionType.SET_SATELLITE_QUEUE:
            import time as _t
            from .app_state import SatelliteTransportInfo
            sats = self._state.satellites
            name = getattr(action, "transport", "rs485") or "rs485"
            transports = dict(sats.transports)
            info = transports.get(name) or SatelliteTransportInfo()
            transports[name] = replace(info, queue_depth=action.depth,
                                       active_job=action.active_job)
            # Legacy totals: transports that never reported a queue count 0.
            depth = sum(t.queue_depth for t in transports.values())
            active = next((t.active_job for t in transports.values() if t.active_job), "")
            self._state = replace(
                self._state,
                satellites=replace(
                    sats,
                    transports=transports,
                    queue_depth=depth,
                    active_job=active,
                    last_update_time=_t.time(),
                ),
            )
            affected.add(StateSlice.SATELLITES)

        elif action.type == ActionType.REMOVE_SATELLITE_NODE:
            import time as _t
            nodes = dict(self._state.satellites.nodes)
            if nodes.pop(action.device_id, None) is not None:
                self._state = replace(
                    self._state,
                    satellites=replace(self._state.satellites, nodes=nodes,
                                       last_update_time=_t.time()),
                )
                affected.add(StateSlice.SATELLITES)

        elif action.type == ActionType.SET_SATELLITE_REGISTRY:
            import time as _t
            from .app_state import (
                SatelliteDiscovered, SatellitePairing, SatelliteTransportInfo,
            )
            sats = self._state.satellites
            kwargs = {}
            if action.transports is not None:
                transports = dict(sats.transports)
                for name, fields in action.transports.items():
                    info = transports.get(name) or SatelliteTransportInfo()
                    # queue_depth/active_job belong to SET_SATELLITE_QUEUE
                    upd = {k: v for k, v in fields.items()
                           if k in SatelliteTransportInfo.__dataclass_fields__
                           and k not in ("queue_depth", "active_job")}
                    transports[name] = replace(info, **upd)
                kwargs["transports"] = transports
            if action.discovered is not None:
                kwargs["discovered"] = tuple(
                    SatelliteDiscovered(**{k: v for k, v in d.items()
                                           if k in SatelliteDiscovered.__dataclass_fields__})
                    for d in action.discovered
                )
            if action.pairing is not None:
                kwargs["pairing"] = replace(sats.pairing, **{
                    k: v for k, v in action.pairing.items()
                    if k in SatellitePairing.__dataclass_fields__})
            if getattr(action, "last_command", None) is not None:
                kwargs["last_command"] = dict(action.last_command)
            if kwargs:
                new_sats = replace(sats, **kwargs)
                if new_sats != sats:
                    self._state = replace(
                        self._state,
                        satellites=replace(new_sats, last_update_time=_t.time()),
                    )
                    affected.add(StateSlice.SATELLITES)

        return affected
    
    def _log_state_change(self, action: Action, old_state: AppState, new_state: AppState) -> None:
        """Log state changes when verbose mode is enabled."""
        action_name = action.type.name if hasattr(action, 'type') else type(action).__name__
        source = action.source.name if hasattr(action, 'source') else 'UNKNOWN'
        
        # Build a summary of what changed
        changes = []
        
        # Check vehicle state changes
        if old_state.vehicle != new_state.vehicle:
            v_old, v_new = old_state.vehicle, new_state.vehicle
            if v_old.speed_kmh != v_new.speed_kmh:
                changes.append(f"speed: {v_old.speed_kmh} -> {v_new.speed_kmh} km/h")
            if v_old.rpm != v_new.rpm:
                changes.append(f"rpm: {v_old.rpm} -> {v_new.rpm}")
            if v_old.ready_mode != v_new.ready_mode:
                changes.append(f"ready: {v_old.ready_mode} -> {v_new.ready_mode}")
            if v_old.gear != v_new.gear:
                changes.append(f"gear: {v_old.gear.name} -> {v_new.gear.name}")
            if v_old.ice_running != v_new.ice_running:
                changes.append(f"ice_running: {v_old.ice_running} -> {v_new.ice_running}")
            if v_old.ice_coolant_temp != v_new.ice_coolant_temp:
                changes.append(f"ice_temp: {v_old.ice_coolant_temp} -> {v_new.ice_coolant_temp}°C")
            if v_old.inverter_temp != v_new.inverter_temp:
                changes.append(f"inv_temp: {v_old.inverter_temp} -> {v_new.inverter_temp}°C")
        
        # Check energy state changes
        if old_state.energy != new_state.energy:
            e_old, e_new = old_state.energy, new_state.energy
            if e_old.battery_soc != e_new.battery_soc:
                changes.append(f"soc: {e_old.battery_soc:.1%} -> {e_new.battery_soc:.1%}")
            if e_old.hv_battery_voltage != e_new.hv_battery_voltage:
                changes.append(f"voltage: {e_old.hv_battery_voltage} -> {e_new.hv_battery_voltage}V")
            if e_old.hv_battery_current != e_new.hv_battery_current:
                changes.append(f"current: {e_old.hv_battery_current} -> {e_new.hv_battery_current}A")
            if e_old.battery_temp != e_new.battery_temp:
                changes.append(f"batt_temp: {e_old.battery_temp} -> {e_new.battery_temp}°C")
            if e_old.charging != e_new.charging:
                changes.append(f"charging: {e_old.charging} -> {e_new.charging}")
        
        # Check audio state changes
        if old_state.audio != new_state.audio:
            a_old, a_new = old_state.audio, new_state.audio
            if a_old.volume != a_new.volume:
                changes.append(f"volume: {a_old.volume} -> {a_new.volume}")
            if a_old.muted != a_new.muted:
                changes.append(f"muted: {a_old.muted} -> {a_new.muted}")
        
        # Check climate state changes
        if old_state.climate != new_state.climate:
            c_old, c_new = old_state.climate, new_state.climate
            if c_old.target_temp != c_new.target_temp:
                changes.append(f"target_temp: {c_old.target_temp} -> {c_new.target_temp}°C")
            if c_old.fan_speed != c_new.fan_speed:
                changes.append(f"fan: {c_old.fan_speed} -> {c_new.fan_speed}")
            if c_old.ac_on != c_new.ac_on:
                changes.append(f"ac: {c_old.ac_on} -> {c_new.ac_on}")
        
        # Check connection state changes
        if old_state.connection != new_state.connection:
            cn_old, cn_new = old_state.connection, new_state.connection
            if cn_old.connected != cn_new.connected:
                changes.append(f"connected: {cn_old.connected} -> {cn_new.connected}")
        
        if changes:
            change_str = ", ".join(changes)
            logger.info(f"[STATE] {action_name} ({source}): {change_str}")
    
    def _reduce_bean_rx(self, a) -> Set[StateSlice]:
        """BEAN frames/stats/ack (fw 2.3.0) -> bean table + powerbox.bean_rx."""
        import time as _t
        from ..comm.bean import update_decoded, update_messages
        now = a.recv_ts or _t.time()
        bean = self._state.bean
        # frames our own transmitter sent are not the car's traffic
        ok = [f for f in a.frames if f.get("ok") and not f.get("own")]
        n_err = len([f for f in a.frames if not f.get("ok") and not f.get("own")])
        # fps over the last 5 s in 1 s buckets (also decays on stats lines)
        sec = int(now)
        buckets = list(bean.rate_buckets)
        shift = sec - bean.rate_sec
        if shift >= len(buckets) or shift < 0:
            buckets = [0] * len(buckets)
        elif shift > 0:
            buckets = buckets[shift:] + [0] * shift
        buckets[-1] += len(ok)
        changes = {"rate_sec": sec, "rate_buckets": tuple(buckets),
                   "last_update_time": now}
        if ok:
            changes["messages"] = update_messages(bean.messages, ok)
            changes["decoded"] = update_decoded(bean.decoded, ok)
            changes["frames_total"] = bean.frames_total + len(ok)
            changes["last_frame_ts"] = max(f["ts"] for f in ok)
        if n_err:
            changes["errors_total"] = bean.errors_total + n_err
        new_bean = replace(bean, **changes)
        rx = dict(self._state.powerbox.bean_rx or {})
        if a.stats:
            rx.update(a.stats)
            rx["enabled"] = bool(a.stats.get("on", 1))
            rx.pop("on", None)
            rx.pop("error", None)
        if a.ack:
            if "on" in a.ack:
                rx["enabled"] = bool(a.ack["on"])
            if a.ack.get("mode") is not None:
                rx["mode"] = a.ack["mode"]
        if a.error:
            rx["error"] = str(a.error)
        if a.raw is not None:
            rx["raw"] = list(a.raw)
        rx["fps"] = round(sum(buckets) / float(len(buckets)), 1)
        rx["last_frame_ts"] = new_bean.last_frame_ts or None
        rx["ts"] = now
        self._state = replace(self._state, bean=new_bean,
                              powerbox=replace(self._state.powerbox, bean_rx=rx))
        return {StateSlice.BEAN, StateSlice.POWERBOX}

    def _notify(self, slices: Set[StateSlice]) -> None:
        """Notify subscribers of affected slices."""
        notified: Set[Subscriber] = set()
        
        for slice_ in slices:
            for callback in self._subscribers[slice_]:
                if callback not in notified:
                    try:
                        callback(self._state)
                    except Exception as e:
                        logger.error(f"Subscriber error: {e}")
                    notified.add(callback)
        
        # Always notify ALL subscribers
        for callback in self._subscribers[StateSlice.ALL]:
            if callback not in notified:
                try:
                    callback(self._state)
                except Exception as e:
                    logger.error(f"Subscriber error: {e}")
                notified.add(callback)
