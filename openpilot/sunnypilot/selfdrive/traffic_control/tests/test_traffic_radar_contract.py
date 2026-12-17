import openpilot.cereal.messaging as messaging
from types import SimpleNamespace

import pytest

from openpilot.cereal.services import SERVICE_LIST
from openpilot.sunnypilot.selfdrive.traffic_control import trafficcontrold
from openpilot.sunnypilot.selfdrive.traffic_control.controller import TrafficControlMode, TrafficControlPhase
from openpilot.sunnypilot.selfdrive.traffic_control.radar_state import TrafficRadarGoPolicy


class FakeParams:
  def __init__(self, reference_dm="50", max_speed_kph="60"):
    self.reference_dm = reference_dm
    self.max_speed_kph = max_speed_kph

  def get(self, key, return_default=False):
    del return_default
    if key == "TeslaTrafficStopReference":
      return self.reference_dm
    if key == "TeslaTrafficControlMaxSpeed":
      return self.max_speed_kph
    return None


def test_independent_traffic_radar_service_uses_the_existing_twenty_hz_slot():
  message = messaging.new_message("trafficRadarState")
  target = message.trafficRadarState
  target.targetPresent = True
  target.controlAllowed = True
  target.distanceToStopPoint = 42.0

  assert message.which() == "trafficRadarState"
  assert target.targetPresent and target.controlAllowed
  assert target.distanceToStopPoint == 42.0
  assert SERVICE_LIST["trafficRadarState"].should_log
  assert SERVICE_LIST["trafficRadarState"].frequency == 20.0
  assert SERVICE_LIST["trafficRadarState"].decimation == 5


def test_traffic_control_is_fixed_enabled_and_preserves_source_parameter_defaults():
  source = trafficcontrold.build_source(FakeParams())

  assert source.controller.config.mode == TrafficControlMode.stopGo
  assert source.go_policy == TrafficRadarGoPolicy.active
  assert source.controller.config.default_stop_reference == 5.0
  assert source.controller.config.max_control_speed == pytest.approx(60.0 / 3.6)


def test_manual_stop_reference_uses_fixed_cp_style_geometry():
  source = trafficcontrold.build_source(FakeParams(reference_dm="20"))

  assert source.controller.config.default_stop_reference == 2.0


def test_control_speed_setting_is_read_as_kph_and_applies_live():
  params = FakeParams(max_speed_kph="60")
  source = trafficcontrold.build_source(params)
  assert source.controller.config.max_control_speed == pytest.approx(60.0 / 3.6)

  params.max_speed_kph = "45"
  trafficcontrold.refresh_source_config(source, params)
  assert source.controller.config.max_control_speed == pytest.approx(45.0 / 3.6)


def test_invalid_parameter_values_use_safe_source_fallbacks():
  source = trafficcontrold.build_source(FakeParams(reference_dm=None, max_speed_kph=None))

  assert source.controller.config.default_stop_reference == 5.0
  assert source.controller.config.max_control_speed == pytest.approx(60.0 / 3.6)


@pytest.mark.parametrize(("reference_dm", "expected"), [("0", 2.0), ("200", 12.0)])
def test_stop_reference_is_clamped_to_supported_geometry(reference_dm, expected):
  source = trafficcontrold.build_source(FakeParams(reference_dm=reference_dm))
  assert source.controller.config.default_stop_reference == expected


@pytest.mark.parametrize(("max_speed_kph", "expected"), [("10", 20.0 / 3.6), ("200", 120.0 / 3.6)])
def test_max_control_speed_is_clamped_to_supported_range(max_speed_kph, expected):
  source = trafficcontrold.build_source(FakeParams(max_speed_kph=max_speed_kph))
  assert source.controller.config.max_control_speed == pytest.approx(expected)


def test_runtime_stop_reference_refresh_applies_when_idle_without_moving_an_active_event():
  params = FakeParams()
  source = trafficcontrold.build_source(params)
  assert source.controller.stop_reference == 5.0

  params.reference_dm = "50"
  trafficcontrold.refresh_source_config(source, params)
  assert source.controller.config.default_stop_reference == 5.0
  assert source.controller.stop_reference == 5.0

  source.controller.phase = TrafficControlPhase.braking
  source.controller.stop_reference = 5.0
  params.reference_dm = "40"
  trafficcontrold.refresh_source_config(source, params)
  assert source.controller.config.default_stop_reference == 4.0
  assert source.controller.stop_reference == 5.0

  source.controller.reset()
  assert source.controller.stop_reference == 4.0


def test_trafficcontrold_publishes_only_the_independent_traffic_radar_service(monkeypatch):
  published = {}

  class FakeSubMaster:
    updated = {"modelV2": True}
    logMonoTime = {"modelV2": 123}

    def __init__(self, services, **kwargs):
      published["subscriptions"] = tuple(services)
      published["submaster_options"] = kwargs
      self.update_count = 0

    def update(self):
      if self.update_count:
        raise StopIteration
      self.update_count += 1

  class FakePubMaster:
    def __init__(self, services):
      published["services"] = tuple(services)

    def send(self, service, message):
      published["sent"] = (service, message)

  message = object()
  source = SimpleNamespace(update=lambda sm, now_ns: message)
  monkeypatch.setattr(trafficcontrold, "config_realtime_process", lambda *args: None)
  monkeypatch.setattr(trafficcontrold, "Params", lambda: object())
  monkeypatch.setattr(trafficcontrold, "build_source", lambda params: source)
  monkeypatch.setattr(trafficcontrold.messaging, "SubMaster", FakeSubMaster)
  monkeypatch.setattr(trafficcontrold.messaging, "PubMaster", FakePubMaster)

  with pytest.raises(StopIteration):
    trafficcontrold.main()

  assert published["services"] == ("trafficRadarState",)
  assert published["sent"] == ("trafficRadarState", message)
  assert {"modelV2", "carState", "carControl", "carStateSP"} <= set(published["subscriptions"])
  assert "radarState" not in published["subscriptions"]
  assert not ({"radarState", "modelV2", "can", "sendcan"} & set(published["services"]))


def test_trafficcontrold_refreshes_runtime_settings_without_restarting(monkeypatch):
  refreshed = []

  class FakeSubMaster:
    updated = {"modelV2": True}
    logMonoTime = {"modelV2": 123}

    def __init__(self, _services, **_kwargs):
      self.update_count = 0

    def update(self):
      if self.update_count >= 20:
        raise StopIteration
      self.update_count += 1

  class FakePubMaster:
    def __init__(self, _services):
      pass

    def send(self, _service, _message):
      pass

  params = FakeParams()
  source = SimpleNamespace(update=lambda _sm, _now_ns: object())
  monkeypatch.setattr(trafficcontrold, "config_realtime_process", lambda *args: None)
  monkeypatch.setattr(trafficcontrold, "Params", lambda: params)
  monkeypatch.setattr(trafficcontrold, "build_source", lambda _params: source)
  monkeypatch.setattr(trafficcontrold, "refresh_source_config", lambda _source, _params: refreshed.append(True))
  monkeypatch.setattr(trafficcontrold.messaging, "SubMaster", FakeSubMaster)
  monkeypatch.setattr(trafficcontrold.messaging, "PubMaster", FakePubMaster)

  with pytest.raises(StopIteration):
    trafficcontrold.main()

  assert refreshed == [True]
