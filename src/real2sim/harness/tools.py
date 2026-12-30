"""Machine-readable routing and deliberately offline model extension boundary."""

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from real2sim.schemas.scene import check


@dataclass(frozen=True)
class ModelRequest:
    tool: str
    inputs: tuple[Path, ...]
    prompt: str
    output_dir: Path


@dataclass(frozen=True)
class ModelResult:
    files: tuple[Path, ...]
    provenance: Path


class ModelAdapter(Protocol):
    def run(self, request: ModelRequest) -> ModelResult: ...


CONTRACTS = {
    "reference_image": ("prompt + optional images", "synthetic references"),
    "segmentation": ("RGB", "masks + instance IDs"),
    "depth": ("RGB + intrinsics", "depth + units + uncertainty"),
    "reconstruction": ("views + masks + calibration", "mesh + scale + object frame"),
    "material_estimation": ("views + object IDs", "PBR maps + prior provenance"),
    "motion_retarget": (
        "annotations + frame transforms",
        "time aligned X5 motion prior",
    ),
}


def invoke(request: ModelRequest) -> ModelResult:
    check(request.tool in CONTRACTS, "Unknown external model tool")
    raise NotImplementedError(request.tool + " disabled. No provider configured.")


def catalog():
    return {
        "assets": {
            "search": "agent asset-search NEEDS.json --output NEW_DIR",
            "acquire": "agent asset-fetch DIR --output SOURCING.json [--resolution 2k]",
            "register": "agent asset-register RUN",
        },
        "local": {
            "critique_form": "agent critique-form RUN",
            "art_prompts": "agent brief",
            "demo": "agent demo VIDEO --output PACKET [--demonstrator robot|human] [--annotations FILE ...]",
            "demo_solve": "agent demo-solve PACKET RIG.json --output ARMS",
            "demo_render": "agent demo-render PACKET MASTER --tracks TRACKS --gpus GPU --output TAKE",
            "demo_fit": "agent demo-fit PACKET TAKE --master MASTER --title TITLE --output FIT",
            "demo_report": "agent demo-report FIT... --output SITE [--preview] [--with-projects]",
            "visual_brief": "agent brief --request REQUEST [--catalog PHOTOS] --output PACKET",
            "visual_render": "agent render PACKET BLEND --author AUTHOR --draft|--previous DRAFT --output RUN",
            "visual_rigs": "agent rigs MASTER SITES --output ORDERS",
            "visual_review_form": "agent critique-form RUN",
            "posed_views": "scan ingest MANIFEST NEW_CAPTURE [--check-key KEY]",
            "arkitscenes": "scan prepare SELECTION ARCHIVES NEW_CAPTURE --video ID",
            "room_brief": "scan brief CAPTURE NEW_DIR [--seen-all]",
            "room_landmarks": "scan measure CAPTURE LANDMARKS NEW_JSON",
            "room_check": "scan check CAPTURE BLEND NEW_DIR",
            "room_render": "scan render CAPTURE BLEND NEW_DIR --design DESIGN [--draft] [--gpu N]",
            "room_rigs": "scan rigs CAPTURE BLEND STATIONS NEW_DIR",
            "route": "agent route MODE ENDPOINT [--input-mode prompt|demonstration] [--reference text|photos|posed]",
            "navigation_route": "agent route create scene --simulator habitat",
            "navigation_doctor": "navigation doctor",
            "navigation_build": "navigation build MASTER CONFIG.json --output NEW_DIR [--gpu N]",
            "navigation_probe": "navigation probe SCENE.glb CONFIG.json --output NEW_DIR [--gpu N]",
            "plan": "agent plan REQUEST",
            "report": "agent report RUN... --output PAGE.html",
            "publish_scene": "agent publish RUN --name ID",
            "inventory": "agent scenes",
            "preflight": "agent doctor",
            "supports": "library supports",
            "produce": "library build-support",
            "augment": "agent augment library:ID --count N --seed S --output NEW [--relations SCHEDULE] [--gpus N ...]",
            "occlusion": "agent occlusion SIGNED_RUN ...",
            "assemble": "agent build REQUEST --output RUN --gpu N",
            "check": "agent verify RUN",
            "check_baseline": "agent verify RUN --baseline",
            "visual_review": "agent review RUN --decision accept|reject --note TEXT --critique REVIEW.json",
            "grasp_candidates": "motion candidates SCENE --operation TASK.json --library DIR --variants 0 1 2",
            "trajectory_plan": "agent plan TRAJECTORY_REQUEST",
            "trajectory_generate": "agent build TRAJECTORY_REQUEST --output NEW_RUN --gpus PHYS RENDER [--renderer blender|isaac]",
            "trajectory_render": "agent render-trajectory ORDER --output NEW_RGB --gpus GPU [--renderer blender|isaac]",
            "trajectory_videos": "agent trajectory-videos RGB --output NEW_VIDEOS",
            "trajectory_verify": "agent verify TRAJECTORY_RUN",
            "motion_diversify": "motion diversify SCENE --operation TASK.json --variants 0 1 2 --gpus PHYS RENDER --output BATCH",
            "motion_compare": "motion compare BATCH... --count N --output SELECTION.json",
            "motion_probe": "motion run SCENE --output NEW_RUN --gpus PHYSICS RENDER --probe",
            "motion_plan": "motion run SCENE --planner {curobo,gpt} --output NEW_RUN --gpus PHYSICS RENDER",
            "motion_verify": "motion verify RUN --replay REPLAY",
            "inference_prepare": "inference prepare NEW_QUEUE --manifest SOURCES.json",
            "inference_plan": "inference plan QUEUE --parallel N",
            "inference_status": "inference status QUEUE",
            "inference_verify": "inference verify QUEUE",
            "inference_teacher": "inference teacher --help",
            "labels_prepare": "labels prepare WORK --source MOTION_DIR [--dense EPISODE_RGB]",
            "labels_reconcile": "labels reconcile FINAL --predictions SEALED_PREDICTIONS",
            "labels_review": "labels review-inputs FINAL --output REVIEW_DIR",
            "labels_export": "labels export --help",
            "labels_verify": "labels verify DATASET",
            "motion_report": "motion report RUN... --output PAGE.html",
            "diagnose": "agent status RUN",
            "batch": "library support-scenes",
            "validate_batch": "library verify-supports",
        },
        "external": {
            k: {"enabled": False, "inputs": a, "outputs": b}
            for k, (a, b) in CONTRACTS.items()
        },
    }


def route(
    mode, through, planner=None, reference=None, *, input_mode="prompt", simulator="isaac"
):
    core = {"create": "create", "adapt": "adapt", "batch": "augment"}
    stages = ["visual", "scene", "trajectory", "dataset"]
    check(mode in core and through in stages, "Unknown mode or endpoint")
    check(reference in (None, "posed", "photos", "text"), "Unknown visual source")
    check(input_mode in ("prompt", "demonstration"), "Unknown input mode")
    check(simulator in ("isaac", "habitat"), "Unknown simulator")
    if simulator == "habitat":
        check(
            mode == "create" and through in ("visual", "scene") and input_mode == "prompt" and not planner,
            "Habitat supports static room creation through visual or scene",
        )
        skills = ["intake", "calibrated" if reference == "posed" else "references", "navigation"]
        return [".agents/skills/r2s-" + k + "/SKILL.md" for k in skills]
    skills = ["intake"]
    if input_mode == "demonstration":
        skills.append("demonstration")
    if mode == "create":
        skills.append("calibrated" if reference == "posed" else "references")
    skills.extend(["assets", core[mode], "visual-review"])
    if through != "visual":
        skills.append("physics")
    if through in ("trajectory", "dataset"):
        skills.append("motion")
        check(planner in (None, "gpt", "curobo"), "unknown planner")
        if planner:
            skills.append("expert" if planner == "curobo" else "teacher")
        skills.append("verify")
    elif planner:
        raise ValueError("planner requires a motion endpoint")
    if through == "dataset" or planner == "gpt":
        skills.append("inference")
    if through == "dataset":
        skills.extend(["annotate", "dataset"])
    return [".agents/skills/r2s-" + k + "/SKILL.md" for k in skills]
