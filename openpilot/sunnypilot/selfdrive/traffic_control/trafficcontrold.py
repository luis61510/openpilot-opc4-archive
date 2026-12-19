#!/usr/bin/env python3

import numpy as np

import openpilot.cereal.messaging as messaging
from openpilot.common.params import Params, UnknownKeyName
from openpilot.common.realtime import Priority, config_realtime_process
from openpilot.sunnypilot.selfdrive.traffic_control import TRAFFIC_SIGNAL_CONTROL_PARAM
from openpilot.sunnypilot.selfdrive.traffic_control.controller import TrafficControlConfig, TrafficControlMode
from openpilot.sunnypilot.selfdrive.traffic_control.radar_state import (
  TrafficRadarGoPolicy,
  TrafficRadarSource,
)


def _get_param_or_default(params: Params, key: str, default: int) -> int:
  # Keep trafficcontrold startable when the device's compiled Params key table
  # is older than the checked-out source tree. The keys are registered in
  # params_keys.h; a stale libparams_c.so can otherwise raise UnknownKeyName.
  try:
    value = params.get(key, return_default=True)
  except UnknownKeyName:
    return default
  return default if value is None else value


def _get_bool_or_default(params: Params, key: str, default: bool) -> bool:
  try:
    return params.get_bool(key)
  except UnknownKeyName:
    return default


def read_source_config(params: Params) -> tuple[TrafficControlConfig, TrafficRadarGoPolicy]:
  reference_dm = _get_param_or_default(params, "TeslaTrafficStopReference", 50)
  max_speed_kph = _get_param_or_default(params, "TeslaTrafficControlMaxSpeed", 60)
  try:
    reference = float(np.clip(float(reference_dm) / 10.0, 2.0, 12.0))
  except (TypeError, ValueError):
    reference = 5.0
  try:
    max_control_speed = float(np.clip(float(max_speed_kph), 20.0, 120.0)) / 3.6
  except (TypeError, ValueError):
    max_control_speed = 60.0 / 3.6
  # Respect the driver's existing Tesla traffic-signal control toggle. If an
  # older C4 Params table does not know the key yet, fail closed (display-only).
  control_enabled = _get_bool_or_default(params, TRAFFIC_SIGNAL_CONTROL_PARAM, False)
  config = TrafficControlConfig(
    # Disabled clears controller evidence instead of running counterfactual
    # Observe sessions. Raw Tesla CAN diagnostics are produced independently.
    mode=TrafficControlMode.stopGo if control_enabled else TrafficControlMode.off,
    default_stop_reference=reference,
    max_control_speed=max_control_speed,
  )
  go_policy = TrafficRadarGoPolicy.active if control_enabled else TrafficRadarGoPolicy.passive
  return config, go_policy


def build_source(params: Params) -> TrafficRadarSource:
  config, go_policy = read_source_config(params)
  return TrafficRadarSource(config, go_policy=go_policy)


def refresh_source_config(source: TrafficRadarSource, params: Params) -> None:
  config, go_policy = read_source_config(params)
  source.controller.set_config(config)
  source.go_policy = go_policy


def main() -> None:
  # C4 exposes CPUs 0-3; CPU 5 is unavailable and sched_setaffinity raises EINVAL.
  config_realtime_process([0, 1, 2, 3], Priority.CTRL_LOW)
  params = Params()
  source = build_source(params)
  model_updates = 0
  services = ['carControl', 'carState', 'modelV2', 'carStateSP']
  sm = messaging.SubMaster(services, poll='modelV2', ignore_alive=['carStateSP'],
                           ignore_avg_freq=['carStateSP'], ignore_valid=['carStateSP'])
  pm = messaging.PubMaster(['trafficRadarState'])

  while True:
    sm.update()
    if sm.updated['modelV2']:
      model_updates += 1
      if model_updates % 20 == 0:
        refresh_source_config(source, params)
      pm.send('trafficRadarState', source.update(sm, sm.logMonoTime['modelV2']))


if __name__ == "__main__":
  main()
