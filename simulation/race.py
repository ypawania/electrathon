"""Deterministic race model shared by the offline baseline and the Gymnasium adapter."""

from dataclasses import dataclass
import math
import random

from simulation.model import REQUIRED_STOPS, STOP_SECONDS, SYNTHETIC_CURVE, Pace, optimize

STOP = 3


@dataclass(frozen=True)
class RaceConfig:
    duration_s: float = 4200.0
    usable_wh: float = 450.0
    cutoff_v: float | None = 10.6
    stop_s: float = STOP_SECONDS
    noise_fraction: float = 0.06

    def __post_init__(self):
        for value in (self.duration_s, self.usable_wh, self.stop_s):
            if not math.isfinite(value) or value <= 0:
                raise ValueError("Race time, budget and stop duration must be finite and positive")
        if not 0 <= self.noise_fraction < 0.5:
            raise ValueError("Uncertainty must be below 50%")
        if self.cutoff_v is not None and not 0 < self.cutoff_v < 30:
            raise ValueError("Cutoff must be in (0, 30) V")


class Race:
    """Three discrete pace options and one pit-stop action.

    Each stop follows a lap. A further lap must follow the final stop for a legal
    finish. The clock and energy budget are state variables over a finite horizon.
    """

    def __init__(self, config=None, curve=SYNTHETIC_CURVE, source="SYNTHETIC"):
        self.config = config or RaceConfig()
        self.curve = tuple(curve)
        if len(self.curve) != STOP or any(not isinstance(pace, Pace) for pace in self.curve):
            raise ValueError("The race needs three Pace entries")
        self.source = source
        self.rng = random.Random()
        self.reset()

    def reset(self, seed=None):
        if seed is not None:
            self.rng.seed(seed)
        self.time_left = self.config.duration_s
        self.energy_left = self.config.usable_wh
        self.laps = 0
        self.stops = 0
        self.can_stop = False
        self.terminated = False
        self.reason = None
        self.scored_laps = 0
        self.last_lap_s = None
        return self.observation(), self.info()

    def observation(self):
        return (
            self.time_left / self.config.duration_s,
            self.energy_left / self.config.usable_wh,
            self.stops / REQUIRED_STOPS,
            float(self.can_stop),
        )

    def info(self):
        legal_finish = self.stops == REQUIRED_STOPS and self.can_stop
        return {
            "source": self.source,
            "laps_completed": self.laps,
            "scored_laps": self.laps if legal_finish else 0,
            "stops_completed": self.stops,
            "legal_finish": legal_finish,
            "remaining_s": self.time_left,
            "remaining_wh": self.energy_left,
            "last_lap_finish_s": self.last_lap_s,
            "reason": self.reason,
        }

    def _lap_can_fit(self, pace, fraction=0):
        if self.config.cutoff_v is not None and (
            pace.minimum_voltage_v is None or pace.minimum_voltage_v < self.config.cutoff_v
        ):
            return False
        return (
            pace.lap_s * (1 + fraction) <= self.time_left and
            pace.energy_wh * (1 + fraction) <= self.energy_left
        )

    def step(self, action):
        if self.terminated:
            raise RuntimeError("Reset the race before stepping after termination")
        if action not in range(STOP + 1):
            raise ValueError("Unknown pace or stop action")
        previous_laps = self.laps
        if action == STOP:
            if not self.can_stop or self.stops >= REQUIRED_STOPS or self.time_left < self.config.stop_s:
                self.reason = "ILLEGAL_STOP"
                self.terminated = True
            else:
                self.time_left -= self.config.stop_s
                self.stops += 1
                self.can_stop = False
        else:
            spread = self.config.noise_fraction
            fraction = self.rng.uniform(-spread, spread)
            pace = self.curve[action]
            if not self._lap_can_fit(pace, fraction):
                self.reason = "LAP_INFEASIBLE"
                self.terminated = True
            else:
                self.time_left -= pace.lap_s * (1 + fraction)
                self.energy_left -= pace.energy_wh * (1 + fraction)
                self.laps += 1
                self.can_stop = True
                self.last_lap_s = self.config.duration_s - self.time_left

        if not self.terminated and not any(
            self._lap_can_fit(pace, -self.config.noise_fraction) for pace in self.curve
        ):
            self.reason = "NO_REMAINING_LAP"
            self.terminated = True
        reward = float(self.laps - previous_laps)
        if self.terminated:
            self.scored_laps = self.info()["scored_laps"]
            reward -= self.laps - self.scored_laps
        return self.observation(), reward, self.terminated, False, self.info()


def baseline_action(race):
    if race.can_stop and race.stops < REQUIRED_STOPS:
        return STOP

    plan = optimize(
        race.time_left, race.energy_left, race.laps, race.stops,
        curve=race.curve, stop_s=race.config.stop_s, uncertainty=race.config.noise_fraction,
        min_voltage_v=race.config.cutoff_v, can_stop_now=race.can_stop,
    )
    if plan["target_lap_s"] is not None:
        return min(range(STOP), key=lambda i: abs(race.curve[i].lap_s - plan["target_lap_s"]))
    return min(range(STOP), key=lambda i: (
        not race._lap_can_fit(race.curve[i], race.config.noise_fraction),
        race.curve[i].energy_wh,
    ))


def run_episode(race, seed, choose_action=baseline_action):
    race.reset(seed)
    cumulative_reward = 0.0
    while not race.terminated:
        _, reward, _, _, info = race.step(choose_action(race))
        cumulative_reward += reward
    return {**info, "reward": cumulative_reward, "seed": seed}
