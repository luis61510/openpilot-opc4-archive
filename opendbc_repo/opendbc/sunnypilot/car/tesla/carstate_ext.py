"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
from enum import StrEnum
import time

from opendbc.car import Bus, create_button_events, structs
from opendbc.can.parser import CANParser
from opendbc.car.common.conversions import Conversions as CV
from opendbc.car.tesla.values import DBC, CANBUS
from opendbc.sunnypilot.car.tesla import map_speed_limit
from opendbc.sunnypilot.car.tesla.values import TeslaFlagsSP

ButtonType = structs.CarState.ButtonEvent.Type

SPEED_AUTO_RESUME_GESTURE_NS = 1_500_000_000


class CarStateExt:
  def __init__(self, CP: structs.CarParams, CP_SP: structs.CarParamsSP):
    self.CP = CP
    self.CP_SP = CP_SP

    self.active_touch_points = 0
    self.map_limit = map_speed_limit.Reader()
    # Fixed +/-5 km/h-or-mph wheel controller state; no user-selectable step.
    self.tesla_speed_button_template = None
    self.tesla_speed_button_template_nanos = 0
    self._tesla_speed_button_last_update_count = 0
    self.tesla_speed_limit_target = 0.0
    self.tesla_speed_limit_target_valid = False
    self.tesla_speed_limit_assist_enabled = None  # No separate toggle is wired here; fall back to valid resolved target
    self.tesla_speed_units = "KPH"
    self.tesla_autopilot_active = False
    self.tesla_manual_speed_adjustment_counter = 0
    self.tesla_speed_auto_resume_gesture_counter = 0
    self._tesla_speed_resume_up_nanos = 0
    self._tesla_speed_resume_down_nanos = 0
    self._tesla_speed_resume_wait_idle = False

  def update_speed_button_template(self, data: bytes, monotonic_nanos: int) -> None:
    if len(data) != 8 or (data[0] & 0x03) != 1:
      return
    raw_tick = data[3] & 0x3F
    right_wheel_released = ((data[1] >> 4) & 0x03) == 1  # SWITCH_OFF
    if raw_tick == 0 and right_wheel_released:
      self.tesla_speed_button_template = bytes(data)
      self.tesla_speed_button_template_nanos = int(monotonic_nanos)
      self._tesla_speed_resume_wait_idle = False
      return

    # Do not retain or refresh a template while the physical wheel is active.
    # Panda applies the same released+idle requirement; mirror it here to avoid
    # repeatedly queueing frames that the hardware safety hook must reject.
    self.tesla_speed_button_template = None
    self.tesla_speed_button_template_nanos = 0
    if raw_tick == 0 or self._tesla_speed_resume_wait_idle:
      return
    signed_tick = raw_tick - 0x40 if raw_tick & 0x20 else raw_tick
    # Only the wheel increments emitted by our Tesla speed-wheel protocol are
    # valid manual speed inputs. Ignore malformed/other mux payload values so
    # they cannot spuriously pause automation or form a resume gesture.
    if signed_tick not in (-5, -1, 1, 5):
      return
    direction = 1 if signed_tick > 0 else -1
    self.tesla_manual_speed_adjustment_counter += 1
    now_ns = int(monotonic_nanos)
    opposite_ns = self._tesla_speed_resume_down_nanos if direction > 0 else self._tesla_speed_resume_up_nanos
    gesture_delta_ns = now_ns - opposite_ns
    if opposite_ns and 0 <= gesture_delta_ns <= SPEED_AUTO_RESUME_GESTURE_NS:
      self.tesla_speed_auto_resume_gesture_counter += 1
      self._tesla_speed_resume_up_nanos = 0
      self._tesla_speed_resume_down_nanos = 0
      self._tesla_speed_resume_wait_idle = True
    elif direction > 0:
      self._tesla_speed_resume_up_nanos = now_ns
      self._tesla_speed_resume_down_nanos = 0
    else:
      self._tesla_speed_resume_down_nanos = now_ns
      self._tesla_speed_resume_up_nanos = 0

  def update_speed_limit_target(self, target: float, valid: bool) -> None:
    self.tesla_speed_limit_target = float(target) if valid else 0.0
    self.tesla_speed_limit_target_valid = bool(valid)

  def update(self, ret: structs.CarState, ret_sp: structs.CarStateSP, can_parsers: dict[StrEnum, CANParser]) -> None:
    cp_party = can_parsers[Bus.party]
    cp_ap_party = can_parsers[Bus.ap_party]
    autopilot_state = int(cp_ap_party.vl["DAS_status"]["DAS_autopilotState"])
    self.tesla_autopilot_active = autopilot_state not in (0, 1, 2)
    units = self.can_define.dv["DI_state"]["DI_speedUnits"].get(int(cp_party.vl["DI_state"]["DI_speedUnits"]), None)
    if units in ("KPH", "MPH"):
      self.tesla_speed_units = units
    if Bus.adas in can_parsers:
      button_state = can_parsers[Bus.adas].message_states.get(0x3C2)
      if button_state is not None and button_state.update_count > self._tesla_speed_button_last_update_count:
        self._tesla_speed_button_last_update_count = button_state.update_count
        if button_state.last_dat:
          self.update_speed_button_template(button_state.last_dat, time.monotonic_ns())
    if self.CP_SP.flags & TeslaFlagsSP.HAS_VEHICLE_BUS:
      cp_adas = can_parsers[Bus.adas]

      prev_active_touch_points = self.active_touch_points
      self.active_touch_points = int(cp_adas.vl["UI_status2"]["UI_activeTouchPoints"])

      finger_count = None
      if self.CP_SP.flags & TeslaFlagsSP.MADS_SCREEN_BUTTON_3_FINGER:
        finger_count = 3
      elif self.CP_SP.flags & TeslaFlagsSP.MADS_SCREEN_BUTTON_4_FINGER:
        finger_count = 4
      elif self.CP_SP.flags & TeslaFlagsSP.MADS_SCREEN_BUTTON_5_FINGER:
        finger_count = 5

      if finger_count is not None:
        ret.buttonEvents = [*create_button_events(self.active_touch_points, prev_active_touch_points,
                                                  {finger_count: ButtonType.lkas})]
    cp_party = can_parsers[Bus.party]

    cp_ap_party = can_parsers[Bus.ap_party]

    speed_units = self.can_define.dv["DI_state"]["DI_speedUnits"].get(int(cp_party.vl["DI_state"]["DI_speedUnits"]), None)
    speed_limit = cp_ap_party.vl["DAS_status"]["DAS_fusedSpeedLimit"]
    fused_limit_state = self.can_define.dv["DAS_status"]["DAS_fusedSpeedLimit"].get(int(speed_limit), None)

    # Resolve both sources in km/h exactly once. A valid map observation may
    # tighten the fused limit, or supply a target when DAS has no valid limit.
    # It can never raise a valid fused limit. Unknown units, SNA values,
    # non-finite values and out-of-range limits are invalid.
    map_kph = self.map_limit.get()
    resolved_limit_kph = map_speed_limit.resolve_kph(
      speed_limit, speed_units, fused_limit_state, map_kph,
    )
    ret_sp.speedLimit = resolved_limit_kph * CV.KPH_TO_MS

    # CarStateSP.speedLimit and the Tesla speed-wheel controller must consume
    # this identical resolved road-limit value (m/s), not a later longitudinal
    # planner cap that may include lead-vehicle or traffic-control constraints.
    self.update_speed_limit_target(ret_sp.speedLimit, resolved_limit_kph > 0.0)


  @staticmethod
  def get_parser(CP: structs.CarParams, CP_SP: structs.CarParamsSP) -> dict[StrEnum, CANParser]:
    messages = {}

    if CP_SP.flags & TeslaFlagsSP.HAS_VEHICLE_BUS:
      # COEXIST_STALK: 右拨杆状态（双拉检测） + 可选 0x238 道路属性帧时间戳追踪
      messages[Bus.adas] = CANParser(
        DBC[CP.carFingerprint][Bus.adas],
        [("SCCM_rightStalk", 20), ("UI_driverAssistMapData", float("nan")), (0x3C2, float("nan"))],
        CANBUS.vehicle,
      )

    return messages
