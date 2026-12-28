"""RoboDojo fixture for action conformance. No policy, scoring or random layout reset."""

from contextlib import nullcontext
from types import SimpleNamespace


class X5Audit:
    def __init__(self, config, app, *, manager, advance, **kwargs):
        self.num_envs = 1
        self.env_seed_list = [0]
        self.step_lim = 10000
        self.dt = manager.dt
        self.robot_manager = manager
        self.scene_manager = SimpleNamespace(layout_manager=SimpleNamespace())
        self.reward_manager = SimpleNamespace(
            step=lambda **kw: None, get_reward=lambda **kw: [0.0]
        )
        self.advance = advance

    def reward_action_context(self, env_idx_list):
        return nullcontext()

    def step(self, meta_control_list):
        self.robot_manager.control_robot(meta_control_list)

    def sim_step(self, render=False):
        self.advance()
