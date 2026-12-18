"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
from enum import StrEnum
import time

from opendbc.car import Bus, create_button_events, structs
from openpilot.common.params import Params
from opendbc.can.parser import CANParser
from opendbc.car.common.conversions import Conversions as CV
from opendbc.car.tesla.values import DBC, CANBUS
from opendbc.sunnypilot.car.tesla import map_speed_limit
from opendbc.sunnypilot.car.tesla.values import TeslaFlagsSP

ButtonType = structs.CarState.ButtonEvent.Type

SPEED_AUTO_RESUME_GESTURE_NS = 1_500_000_000
SPEED_LIMIT_ASSIST_MODE = 3  # Mode.assist in openpilot.sunnypilot.selfdrive.controls.lib.speed_limit.common
SPEED_LIMIT_PARAMS_REFRESH_NS = 1_000_000_000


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
    self.tesla_speed_limit_assist_enabled = False
    self.tesla_speed_units = "KPH"
    self.tesla_autopilot_active = False
    self.tesla_manual_speed_adjustment_counter = 0
    self.tesla_speed_auto_resume_gesture_counter = 0
    self._tesla_speed_resume_up_nanos = 0
    self._tesla_speed_resume_down_nanos = 0
    self._tesla_speed_resume_wait_idle = False
    self.params = Params()
    self._speed_limit_params_refresh_nanos = 0

  def update_speed_button_template(self, data: bytes, monotonic_nanos: int) -> None:
    if len(data) != 8 or (data[0] & 0x03) != 1:
      return
    raw_tick = data[3] & 0x3F
    if raw_tick == 0:
      self.tesla_speed_button_template = bytes(data)
      self.tesla_speed_button_template_nanos = int(monotonic_nanos)
      self._tesla_speed_resume_wait_idle = False
      return
    if self._tesla_speed_resume_wait_idle:
      return
    signed_tick = raw_tick - 0x40 if raw_tick & 0x20 else raw_tick
    direction = 1 if signed_tick > 0 else -1
    self.tesla_manual_speed_adjustment_counter += 1
    now_ns = int(monotonic_nanos)
    opposite_ns = self._tesla_speed_resume_down_nanos if direction > 0 else self._tesla_speed_resume_up_nanos
    if opposite_ns and now_ns - opposite_ns <= SPEED_AUTO_RESUME_GESTURE_NS:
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
    if self.can_define.dv["DAS_status"]["DAS_fusedSpeedLimit"].get(int(speed_limit), None) in ["NONE", "UNKNOWN_SNA"]:
      ret_sp.speedLimit = 0
    else:
      if speed_units == "KPH":
        ret_sp.speedLimit = speed_limit * CV.KPH_TO_MS
      elif speed_units == "MPH":
        ret_sp.speedLimit = speed_limit * CV.MPH_TO_MS

    # Only a matched, confirmed map observation may tighten the fused cap.
    map_kph = self.map_limit.get()
    if map_kph > 0.0:
      ret_sp.speedLimit = map_speed_limit.select_kph(ret_sp.speedLimit * CV.MS_TO_KPH, map_kph) * CV.KPH_TO_MS

    # Feed the same fused vehicle/map limit that is published as carStateSP.speedLimit
    # into the Tesla wheel controller. Keep the Params read off the 100 Hz hot path.
    now_nanos = time.monotonic_ns()
    if now_nanos - self._speed_limit_params_refresh_nanos >= SPEED_LIMIT_PARAMS_REFRESH_NS:
      mode = self.params.get("SpeedLimitMode", return_default=True)
      self.tesla_speed_limit_assist_enabled = (
        bool(self.CP_SP.flags & TeslaFlagsSP.AUTO_SPEED_LIMIT) and mode == SPEED_LIMIT_ASSIST_MODE
      )
      self._speed_limit_params_refresh_nanos = now_nanos
    self.update_speed_limit_target(ret_sp.speedLimit, ret_sp.speedLimit > 0.0)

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
