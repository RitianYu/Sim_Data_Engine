"""Integration with the RoboDojo distribution in the validated Luminis simulator."""

from pathlib import Path
import os
from types import SimpleNamespace
from unittest.mock import patch


def prepare():
    from omegaconf import OmegaConf as OC
    from env.robot_manager.robot_manager import RobotManager
    from env.environment.base_env import DEFAULT_PHYSX_CONFIG
    from isaaclab.sim import SimulationCfg, PhysxCfg

    root = Path(os.environ["DOJO"])
    cfg = OC.load(root / "env_cfg/arx_x5.yml")

    def section(k):
        return OC.load(root / "env_cfg" / k / (cfg.config[k] + ".yml"))

    sim = section("sim")
    robots = section("robot")
    for r in robots.robots:
        r.need_planner = False
    manager = RobotManager(1, sim.scene.env_spacing, robots, sim.dt, "cpu")
    scene = manager._get_SceneCfg(1, sim.scene.env_spacing)
    cam = section("camera")
    manager._load_camera_cfg(cam)
    cfg.update(
        dict(
            task_name="X5Audit",
            policy_name="RecordedActions",
            num_envs=1,
            seed=0,
            eval_num=1,
        )
    )
    return (
        SimulationCfg(
            device="cpu",
            use_fabric=False,
            dt=sim.dt,
            render_interval=sim.render_interval,
            physx=PhysxCfg(**DEFAULT_PHYSX_CONFIG),
        ),
        scene,
        (manager, cam, cfg),
    )


def connect(info, sim, scene, app, step, work):
    import task.RoboDojo.tasks as tasks
    from src.eval_client import eval_env
    from env.seed_manager import seed_manager
    from omegaconf import OmegaConf as OC

    manager, cam, cfg = info
    manager.initialize(SimpleNamespace(scene=scene, sim=sim))
    manager.reset()
    tasks.__path__.append(str(Path(__file__).parent / "fixtures"))
    catalog = work / "Eval_Layout/RoboDojo/arx_x5/0"
    catalog.mkdir(parents=True)
    # Supply recorded actions in-process. Only disconnect the unused websocket and
    # isolate the seed directory. EvalEnv validates, interpolates and applies controls.
    config = OC.create(dict(eval_cfg=cfg, deploy_cfg=dict(port=1)))
    with (
        patch.object(seed_manager, "ASSETS_PATH", str(work)),
        patch.object(eval_env, "WsModelClient", return_value=None),
    ):
        env = eval_env.create_eval_env(config, app, manager=manager, advance=step)
    print(
        "OFFICIAL",
        eval_env.__file__,
        env.robot_action_dim_info,
        env.obs_manager.collect_interval,
        flush=True,
    )
    return env
