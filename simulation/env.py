"""Gymnasium environment for optional offline reinforcement-learning research."""

try:
    import gymnasium as gym
    import numpy as np
except ImportError as exc:
    raise ImportError("Install the optional simulation gym extra for RaceEnv") from exc

from simulation.race import Race, STOP


class RaceEnv(gym.Env):
    metadata = {"render_modes": []}

    def __init__(self, *args, **kwargs):
        super().__init__()
        self.race = Race(*args, **kwargs)
        self.action_space = gym.spaces.Discrete(STOP + 1)
        self.observation_space = gym.spaces.Box(0.0, 1.0, (4,), dtype=np.float32)

    def reset(self, *, seed=None, options=None):
        super().reset(seed=seed)
        race_seed = int(self.np_random.integers(0, 2**32))
        observation, info = self.race.reset(race_seed)
        return np.asarray(observation, dtype=np.float32), info

    def step(self, action):
        if not self.action_space.contains(action):
            raise ValueError("Action outside RaceEnv action space")
        observation, reward, terminated, truncated, info = self.race.step(int(action))
        return np.asarray(observation, dtype=np.float32), reward, terminated, truncated, info
