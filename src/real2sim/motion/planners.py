"""Identity and action provenance for a single trajectory, independent of the scene request."""

PLANNERS = {
    "gpt": dict(
        mode="teacher", policy="independent_gpt", decision_source="native_macro"
    ),
    "curobo": dict(
        mode="expert", policy="curobo_ik_prm", decision_source="planned_macro"
    ),
}


def select(planner, probe, teacher_port):
    if teacher_port is not None and (probe or not 1024 <= teacher_port <= 65535):
        raise ValueError("bad teacher configuration")
    if planner is None:
        if teacher_port is None:
            return dict(mode="probe" if probe else "relay")
        planner = "gpt"
    if planner not in PLANNERS or probe:
        raise ValueError("incompatible planner")
    if (planner == "gpt") != (teacher_port is not None):
        raise ValueError("only GPT requires an isolated teacher port")
    return dict(planner=planner, **PLANNERS[planner])


def check_source(cfg):
    # Earlier Teacher logs had the same policy and macro fields but no planner key.
    name = cfg.get("planner", "gpt" if cfg["mode"] == "teacher" else None)
    if name not in PLANNERS or any(cfg.get(k) != v for k, v in PLANNERS[name].items()):
        raise ValueError("inconsistent planner source")
    if "variant" in cfg or "recipe" in cfg:
        from real2sim.grasp.paths import recipe

        if (
            name != "curobo"
            or "variant" not in cfg
            or cfg.get("recipe") != recipe(cfg["variant"])
        ):
            raise ValueError("inconsistent cuRobo variant")
    if not 1 <= cfg.get("hold_ticks", 1) <= 100:
        raise ValueError("invalid planner hold")
    return name
