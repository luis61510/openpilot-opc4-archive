import math

from opendbc.sunnypilot.car.tesla.map_speed_limit import resolve_kph, select_kph


def test_resolve_kph_converts_vehicle_units():
  assert resolve_kph(80, "KPH", None, 0) == 80
  assert resolve_kph(4, "KPH", None, 0) == 4
  assert math.isclose(resolve_kph(50, "MPH", None, 0), 80.4672)


def test_matched_map_limit_only_tightens_fused_limit():
  assert resolve_kph(80, "KPH", None, 60) == 60
  assert resolve_kph(50, "KPH", None, 60) == 50


def test_valid_map_limit_can_supply_target_when_fused_limit_is_unavailable():
  assert resolve_kph(0, "KPH", "NONE", 45) == 45
  assert resolve_kph(55, "KPH", "UNKNOWN_SNA", 45) == 45


def test_unknown_units_and_invalid_fused_values_are_not_used():
  assert resolve_kph(80, "UNKNOWN", None, 0) == 0
  assert resolve_kph(float("nan"), "KPH", None, 0) == 0
  assert resolve_kph(float("inf"), "KPH", None, 0) == 0
  assert resolve_kph(251, "KPH", None, 0) == 0


def test_invalid_map_values_cannot_raise_or_replace_a_valid_fused_limit():
  for mapped in (float("nan"), float("inf"), 0, 4, 151, -1):
    assert select_kph(70, mapped) == 70
  assert select_kph(0, float("nan")) == 0
