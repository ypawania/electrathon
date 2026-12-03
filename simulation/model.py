"""Pure advisory battery model and discrete pace strategy search."""

from dataclasses import dataclass
from math import exp, floor, isfinite


@dataclass(frozen=True)
class BatteryProfile:
    name: str = "Interstate MTX-35 AGM"
    nominal_v: float = 12.0
    nominal_ah: float = 55.0
    reserve_minutes_at_25a: float = 100.0
    starting_soc: float | None = 1.0
    reference_current_a: float = 2.75
    peukert_exponent: float = 1.0
    internal_resistance_ohm: float | None = None
    cutoff_v: float | None = None
    ocv_empty_v: float = 11.8
    ocv_full_v: float = 12.8
    reference_temp_c: float = 25.0
    ocv_temp_coefficient_v_per_c: float = 0.0
    max_gap_s: float = 3.0
    smoothing_s: float = 30.0
    calibrated: bool = False

    def __post_init__(self):
        positive = (self.nominal_v, self.nominal_ah, self.reference_current_a,
                    self.max_gap_s, self.smoothing_s)
        if not all(isfinite(value) and value > 0 for value in positive):
            raise ValueError("Battery capacity, voltage, reference current and times must be positive")
        if self.starting_soc is not None and not 0 <= self.starting_soc <= 1:
            raise ValueError("Starting SoC must be a fraction in [0, 1]")
        if not 1 <= self.peukert_exponent <= 2:
            raise ValueError("Peukert exponent outside [1, 2]")
        if self.internal_resistance_ohm is not None and not 0 <= self.internal_resistance_ohm < 1:
            raise ValueError("Internal resistance must be in [0, 1) ohm")
        if self.cutoff_v is not None and not 0 < self.cutoff_v < 30:
            raise ValueError("Controller cutoff must be in (0, 30) V")
        if not 0 < self.ocv_empty_v < self.ocv_full_v < 30:
            raise ValueError("Invalid open-circuit voltage range")
        if not all(isfinite(x) for x in (self.reference_temp_c, self.ocv_temp_coefficient_v_per_c)):
            raise ValueError("Invalid voltage-temperature configuration")


def _valid(value, minimum, maximum):
    return value is not None and isfinite(value) and minimum <= value <= maximum


class BatteryEstimator:
    def __init__(self, profile: BatteryProfile | None = None):
        self.profile = profile or BatteryProfile()
        self.ah_used = 0.0
        self.wh_used = 0.0
        self.equivalent_ah_used = 0.0
        self.smoothed_power_w = None
        self.temp_c = None
        self._previous = None
        self._has_gap = False

    @property
    def remaining_ah(self):
        profile = self.profile
        if profile.starting_soc is None:
            return None
        initial = profile.starting_soc * profile.nominal_ah
        return max(0.0, min(profile.nominal_ah, initial - self.equivalent_ah_used))

    def _rate_factor(self, current_a):
        profile = self.profile
        return max(1.0, current_a / profile.reference_current_a) ** (profile.peukert_exponent - 1)

    def usable_energy(self, candidate_power_w: float | None = None):
        """Estimate remaining Wh at constant load, honoring a configured modeled voltage floor."""
        remaining = self.remaining_ah
        if remaining is None:
            return None
        profile = self.profile
        current = max(0.0, candidate_power_w or 0.0) / profile.nominal_v
        if profile.cutoff_v is not None and profile.internal_resistance_ohm is not None:
            sag_v = current * profile.internal_resistance_ohm
            temperature_shift = 0.0 if self.temp_c is None else (
                self.temp_c - profile.reference_temp_c
            ) * profile.ocv_temp_coefficient_v_per_c
            span = profile.ocv_full_v - profile.ocv_empty_v
            floor_soc = max(0.0, (profile.cutoff_v + sag_v - profile.ocv_empty_v - temperature_shift) / span)
            remaining = max(0.0, remaining - floor_soc * profile.nominal_ah)
        return remaining * profile.nominal_v / self._rate_factor(current)

    def candidate_runtime_s(self, demand_w: float | None):
        if demand_w is None or not isfinite(demand_w) or demand_w <= 1:
            return None
        usable = self.usable_energy(demand_w)
        return None if usable is None else 3600 * usable / demand_w

    def update(self, voltage_v, current_a, temp_c, dt_s):
        """First point anchors integration. Adjacent valid points use trapezoidal integration."""
        power_w = None
        warnings = []
        if _valid(voltage_v, 0, 30) and _valid(current_a, -200, 200):
            power_w = voltage_v * current_a
            if self._previous is not None and _valid(dt_s, 0, self.profile.max_gap_s):
                previous_current, previous_power = self._previous
                hours = dt_s / 3600
                self.ah_used += hours * (previous_current + current_a) / 2
                self.wh_used += hours * (previous_power + power_w) / 2
                equivalent_current = (
                    previous_current * self._rate_factor(previous_current) +
                    current_a * self._rate_factor(current_a)
                ) / 2
                self.equivalent_ah_used += hours * equivalent_current
                demand = max(0, power_w)
                alpha = 1 - exp(-dt_s / self.profile.smoothing_s)
                self.smoothed_power_w = (1 - alpha) * self.smoothed_power_w + alpha * demand
            else:
                self._has_gap |= self._previous is not None or dt_s is not None and dt_s > 0
                self.smoothed_power_w = max(0, power_w)
            self._previous = (current_a, power_w)
        else:
            self._previous = None
            self.smoothed_power_w = None
            self._has_gap = True
            warnings.append("ELECTRICAL_SAMPLE_UNAVAILABLE")

        self.temp_c = temp_c if _valid(temp_c, -55, 125) else None
        if self._has_gap:
            warnings.append("INTEGRATION_GAP")
        if self.profile.cutoff_v is None:
            warnings.append("CONTROLLER_CUTOFF_UNKNOWN")
        elif _valid(voltage_v, 0, 30) and voltage_v <= self.profile.cutoff_v:
            warnings.append("LOW_TERMINAL_VOLTAGE")
        if self.temp_c is None:
            warnings.append("TEMPERATURE_UNAVAILABLE")
        remaining = self.remaining_ah
        if remaining is None:
            warnings.append("STARTING_SOC_UNKNOWN")
        usable = self.usable_energy(self.smoothed_power_w)
        return {
            "status": "ESTIMATE_ONLY" if self.profile.calibrated else "UNCALIBRATED",
            "ah_used": self.ah_used,
            "wh_used": self.wh_used,
            "soc": None if remaining is None else remaining / self.profile.nominal_ah,
            "remaining_ah": remaining,
            "runtime_s": self.candidate_runtime_s(self.smoothed_power_w),
            "smoothed_power_w": self.smoothed_power_w,
            "power_w": power_w,
            "usable_wh": usable,
            "warnings": warnings,
        }


@dataclass(frozen=True)
class Pace:
    lap_s: float
    energy_wh: float
    minimum_voltage_v: float | None = None

    def __post_init__(self):
        if not isfinite(self.lap_s) or not isfinite(self.energy_wh) or min(self.lap_s, self.energy_wh) <= 0:
            raise ValueError("Pace time and energy must be finite and positive")
        if self.minimum_voltage_v is not None and not 0 < self.minimum_voltage_v <= 30:
            raise ValueError("Pace voltage outside (0, 30] V")


SYNTHETIC_CURVE = (Pace(65, 5.0, 11.7), Pace(54, 5.75, 11.4), Pace(46, 7.0, 10.9))
REQUIRED_STOPS = 2
STOP_SECONDS = 35.0


def optimize(remaining_s, usable_wh, laps_completed=0, stops_completed=0, *,
             curve=SYNTHETIC_CURVE, stop_s=STOP_SECONDS, uncertainty=0.08,
             min_voltage_v=None, min_lap_s=None, max_lap_s=None,
             can_stop_now=None, source=None):
    """Search discrete pace mixtures for the most laps, then earliest finish."""
    if not isfinite(stop_s) or stop_s <= 0 or not 0 <= uncertainty < 1:
        raise ValueError("Stop time must be positive and uncertainty in [0, 1)")
    if not isinstance(laps_completed, int) or not isinstance(stops_completed, int) or laps_completed < 0 or stops_completed < 0:
        raise ValueError("Completed laps and stops must be nonnegative counts")
    stops = max(0, REQUIRED_STOPS - stops_completed)
    candidate_source = source or ("SYNTHETIC" if curve is SYNTHETIC_CURVE else "CUSTOM_CURVE")
    result = dict(status="INSUFFICIENT_DATA", source=candidate_source, additional_laps=0,
                  total_laps=laps_completed if stops == 0 else None, target_lap_s=None,
                  finish_in_s=None, expected_wh=None, remaining_stops=stops, pace_laps=[])
    if remaining_s is None or usable_wh is None:
        return result
    if not all(isfinite(value) for value in (remaining_s, usable_wh)):
        raise ValueError("Race time and usable energy must be finite")
    result["status"] = "NO_FEASIBLE_PLAN"
    time_budget = remaining_s - stops * stop_s
    if min(time_budget, usable_wh) <= 0:
        return result

    # One lap separates consecutive stops, with a lap after the last stop.
    if can_stop_now is None:
        can_stop_now = laps_completed > 0
    minimum_laps = max(1, stops + int(stops > 0 and not can_stop_now))
    candidates = []
    for pace in curve:
        if min_lap_s is not None and pace.lap_s < min_lap_s:
            continue
        if max_lap_s is not None and pace.lap_s > max_lap_s:
            continue
        if min_voltage_v is not None and (pace.minimum_voltage_v is None or pace.minimum_voltage_v < min_voltage_v):
            continue
        candidates.append(pace)
    if not candidates:
        return result

    # Remove choices dominated in both time and energy under the voltage filter.
    paces = sorted(candidates, key=lambda pace: (pace.lap_s, pace.energy_wh))
    frontier = []
    lowest_energy = float("inf")
    for pace in paces:
        if pace.energy_wh < lowest_energy:
            frontier.append(pace)
            lowest_energy = pace.energy_wh
    budget_s = time_budget / (1 + uncertainty)
    budget_wh = usable_wh / (1 + uncertainty)
    best_counts = None
    best = (0, 0, 0)

    def search(index, time_left, energy_left, counts, laps, elapsed, energy):
        nonlocal best, best_counts
        pace = frontier[index]
        maximum = floor(min(time_left / pace.lap_s, energy_left / pace.energy_wh) + 1e-10)
        last = index == len(frontier) - 1
        if last and laps + maximum >= minimum_laps:
            score = (laps + maximum, -elapsed - maximum * pace.lap_s,
                     -energy - maximum * pace.energy_wh)
            if score > best:
                best, best_counts = score, [*counts, maximum]
        if last:
            return
        min_energy = frontier[-1].energy_wh
        for count in range(maximum, -1, -1):
            used_s = count * pace.lap_s
            used_wh = count * pace.energy_wh
            more_s = time_left - used_s
            more_wh = energy_left - used_wh
            upper_laps = laps + count + floor(min(
                more_s / frontier[index + 1].lap_s, more_wh / min_energy,
            ) + 1e-10)
            if upper_laps >= max(best[0], minimum_laps):
                search(index + 1, more_s, more_wh, [*counts, count],
                       laps + count, elapsed + used_s, energy + used_wh)

    search(0, budget_s, budget_wh, [], 0, 0.0, 0.0)
    if best_counts is not None:
        laps, negative_time, negative_energy = best
        mix = [
            {"lap_s": pace.lap_s, "laps": count}
            for pace, count in zip(frontier, best_counts) if count
        ]
        result.update(
            status="ADVISORY", additional_laps=laps, total_laps=laps_completed + laps,
            target_lap_s=mix[0]["lap_s"], finish_in_s=-negative_time * (1 + uncertainty) + stops * stop_s,
            expected_wh=-negative_energy, pace_laps=mix,
        )
    return result
