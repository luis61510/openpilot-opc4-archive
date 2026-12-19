"""
Copyright (c) 2026-, Zeph Leggett.

This file is part of zoompilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import time

from opendbc.car import structs
from opendbc.sunnypilot.car.stock_ecu import StockEcuState
from openpilot.common.params import Params
from openpilot.sunnypilot.selfdrive.car.stock_ecu_handback import StockEcuHandBackServer
from openpilot.sunnypilot.selfdrive.controls.lib.speed_limit.common import Mode
from openpilot.sunnypilot.selfdrive.traffic_control.tesla_observer import (
  TeslaTrafficControlObserver, publish_tesla_traffic_control,
)


class CardExt:
  """sunnypilot's per-frame hooks into card, one object so card.py carries one-line call sites.

  Ordering contract with card.state_update: update_v_cruise_post runs after update_v_cruise
  and initialize_v_cruise and before CS.vCruise is read, so the reconciled setpoint is the
  one published. sm is card's SubMaster, already updated this frame.
  """

  def __init__(self, CP: structs.CarParams, CP_SP: structs.CarParamsSP, params: Params, sm, v_cruise_helper, CI) -> None:
    self.sm = sm
    self.params = params
    self.brand = CP.brand
    self.traffic_control_observer = TeslaTrafficControlObserver() if self.brand == 'tesla' else None
    self.v_cruise_helper = v_cruise_helper
    # The stock ECU transition contract (opendbc/sunnypilot/car/stock_ecu.py): a controller that
    # silences a stock ECU under openpilot longitudinal exposes `stock_ecu_state`; nothing
    # brand-specific is read here. The hand-back server answers the lifecycle's requests off it.
    self.controller = CI.CC
    self.car_state = CI.CS
    self.handback = StockEcuHandBackServer(params)
    # Match om1015-model: automatic Tesla speed-wheel control is gated by the
    # configured Speed Limit Assist mode, not by a second per-frame resolver flag.
    self.speed_limit_assist_configured = params.get("SpeedLimitMode", return_default=True) == Mode.assist

  def observe_traffic_can(self, can_list, CS_SP) -> None:
    if self.traffic_control_observer is None:
      return
    now_ns = time.monotonic_ns()
    # card.py supplies list[list[CanData]], not timestamped packet tuples.
    # The CAN socket drain occurs immediately before this hook, so stamp this batch
    # with the monotonic receive time used by the observer's freshness contract.
    self.traffic_control_observer.update(can_list, now_ns)
    publish_tesla_traffic_control(CS_SP, self.traffic_control_observer.snapshot(now_ns))

  def update_v_cruise_post(self, CS, CS_SP) -> None:
    # Keep Tesla's wheel-based automatic set-speed controller fed by the
    # same validated speed-limit resolver used by longitudinal planning.
    if self.brand == "tesla":
      state = self.car_state
      try:
        plan = self.sm["longitudinalPlanSP"]
        plan_valid = (self.sm.seen["longitudinalPlanSP"] and self.sm.valid["longitudinalPlanSP"] and
                      time.monotonic() - self.sm.recv_time["longitudinalPlanSP"] <= 0.2)
        resolver = plan.speedLimit.resolver
        assist_enabled = self.speed_limit_assist_configured
        limit_valid = bool(resolver.speedLimitValid or resolver.speedLimitLastValid)
        target = float(resolver.speedLimitFinalLast)
        state.tesla_speed_limit_assist_enabled = assist_enabled
        state.update_speed_limit_target(target, plan_valid and assist_enabled and limit_valid and target > 0.0)
      except (AttributeError, KeyError, TypeError):
        state.tesla_speed_limit_assist_enabled = False
        state.update_speed_limit_target(0.0, False)
    helper = self.v_cruise_helper
    # the regime the reconciler gates on, from the same messages this frame saw
    helper.update_plan_regime(self.sm['longitudinalPlanSP'], self.sm['carControlSP'])
    helper.reconcile_setpoint_with_dash(CS)
    # publish the arbiter's session (plannerd mirrors it; the ICBM servo freezes on a prompt)
    helper.cruise_arbiter.fill_msg(CS_SP)
    # whether ICBM drives the set speed: card's call, read by every other process
    CS_SP.zoompilot.icbmActivation = helper.icbm_latch.activation
    # the driver's view of the stock ECU, for the engage-press alert (stockEcuNotReady)
    CS_SP.zoompilot.stockEcu = str(self.stock_ecu_state)
    # a second, opposite-direction distance button, on the brands whose carstate exposes one
    CS_SP.zoompilot.distanceFarther = bool(getattr(self.car_state, "distance_more_button", 0))
    # the EPS re-arming after the car's lane keep came back on, on the brands that track it
    CS_SP.zoompilot.lkasArming = bool(getattr(self.car_state, "lkas_arming", False))

  @property
  def stock_ecu_state(self) -> StockEcuState:
    return getattr(self.controller, "stock_ecu_state", StockEcuState.NOT_NEEDED)

  def controls_update(self, CS, CC, CC_SP: structs.CarControlSP) -> structs.CarControlSP:
    """Runs just before CI.apply on the converted CarControlSP struct, which it may edit."""
    self.v_cruise_helper.cruise_arbiter.gate_send_button(CC_SP)
    self.handback.update(CC.enabled, self.stock_ecu_state, CC_SP)
    return CC_SP

  def update_params(self) -> None:
    # rides card's params thread, keeping param reads off the 100 Hz path
    self.handback.update_params()
    self.speed_limit_assist_configured = self.params.get("SpeedLimitMode", return_default=True) == Mode.assist
