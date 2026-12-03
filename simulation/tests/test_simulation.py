import unittest

from simulation.model import BatteryEstimator, BatteryProfile, Pace, optimize
from simulation.race import Race, RaceConfig, STOP, run_episode


class BatteryTests(unittest.TestCase):
    def test_charge_energy_and_signed_current(self):
        battery = BatteryEstimator()
        battery.update(12, 36, 24, None)
        for _ in range(10):
            data = battery.update(12, 36, 24, 1)
        self.assertAlmostEqual(data["ah_used"], 0.1)
        self.assertAlmostEqual(data["wh_used"], 1.2)
        self.assertAlmostEqual(data["runtime_s"], 5490)
        self.assertEqual(data["status"], "UNCALIBRATED")
        battery.update(12, -36, 24, 1)
        charged = battery.update(12, -36, 24, 1)
        self.assertAlmostEqual(charged["ah_used"], 0.09)

    def test_missing_data_does_not_bridge_gap(self):
        battery = BatteryEstimator(BatteryProfile(starting_soc=None))
        battery.update(12, 25, None, None)
        battery.update(None, 25, None, 1)
        self.assertEqual(battery.update(12, 25, None, 1)["wh_used"], 0)
        data = battery.update(12, 25, None, 50)
        self.assertIsNone(data["soc"])
        self.assertIsNone(data["runtime_s"])
        self.assertIn("INTEGRATION_GAP", data["warnings"])

    def test_sag_constraints_and_rate_derating(self):
        standard = BatteryEstimator()
        configured = BatteryEstimator(BatteryProfile(
            cutoff_v=11.2, internal_resistance_ohm=0.02, peukert_exponent=1.2,
        ))
        self.assertLess(configured.candidate_runtime_s(600), standard.candidate_runtime_s(600))
        data = configured.update(11.0, 50, 30, None)
        self.assertIn("LOW_TERMINAL_VOLTAGE", data["warnings"])


class StrategyTests(unittest.TestCase):
    def test_reserves_two_stops_and_required_laps(self):
        curve = (Pace(60, 10, 12),)
        self.assertEqual(optimize(175, 100, curve=curve, uncertainty=0)["status"], "NO_FEASIBLE_PLAN")
        result = optimize(250, 30, curve=curve, uncertainty=0)
        self.assertEqual(result["additional_laps"], 3)
        self.assertEqual(result["finish_in_s"], 250)
        self.assertEqual(optimize(250, 29, curve=curve, uncertainty=0)["status"], "NO_FEASIBLE_PLAN")

    def test_mixed_pace_improves_over_constant_plans(self):
        result = optimize(110, 13, 4, 2, curve=(Pace(40, 10), Pace(70, 3)), uncertainty=0)
        self.assertEqual(result["additional_laps"], 2)
        self.assertEqual(result["finish_in_s"], 110)
        self.assertEqual(result["pace_laps"], [{"lap_s": 40, "laps": 1}, {"lap_s": 70, "laps": 1}])

    def test_tiebreak_and_voltage(self):
        curve = (Pace(60, 11, 11.5), Pace(50, 11, 10.8))
        self.assertEqual(optimize(200, 33, 4, 2, curve=curve, uncertainty=0)["target_lap_s"], 50)
        self.assertEqual(
            optimize(200, 33, 4, 2, curve=curve, uncertainty=0, min_voltage_v=11)["target_lap_s"], 60,
        )
        self.assertEqual(optimize(200, None)["status"], "INSUFFICIENT_DATA")


class RaceTests(unittest.TestCase):
    def test_determinism_and_legality(self):
        race = Race()
        first = run_episode(race, 42)
        self.assertEqual(first, run_episode(race, 42))
        self.assertNotEqual(first, run_episode(race, 43))
        self.assertTrue(first["legal_finish"])
        self.assertEqual(first["stops_completed"], 2)
        self.assertEqual(first["reward"], first["laps_completed"])

    def test_infeasible_lap_uses_no_resource(self):
        race = Race(RaceConfig(usable_wh=1))
        _, reward, terminated, _, result = race.step(0)
        self.assertTrue(terminated)
        self.assertEqual(reward, 0)
        self.assertEqual(result["laps_completed"], 0)
        self.assertEqual(result["remaining_wh"], 1)

    def test_illegal_stop_and_no_unearned_laps(self):
        race = Race()
        self.assertEqual(race.step(STOP)[-1]["reason"], "ILLEGAL_STOP")
        race.reset(42)
        self.assertEqual(race.step(0)[1], 1)
        race.step(STOP)
        self.assertEqual(race.step(STOP)[1], -1)
        self.assertEqual(race.info()["scored_laps"], 0)

    def test_gymnasium_checker_when_installed(self):
        try:
            from gymnasium.utils.env_checker import check_env
        except ImportError:
            self.skipTest("Optional Gymnasium dependency unavailable")
        from simulation.env import RaceEnv

        check_env(RaceEnv(), skip_render_check=True)
