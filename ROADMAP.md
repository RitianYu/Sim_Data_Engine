# Real2Sim Roadmap

Real2Sim is in active development. Scope and supported commands are described in the [usage guide](README.md) and [installation guide](docs/installation.md).

## Available

- Shared visual review for text, calibrated or uncalibrated imagery, and action videos.
- Editable Blender demonstration reconstruction with optional motion annotations, separate movie review and synchronized comparison.

- Scene authoring, review and layout edits with a fixed dual-arm X5 rig.
- Seeded Pick fixture variants with support relations, robot initialization, head camera and lighting changes, independent scene review and occlusion analysis.
- Geometry audits, collider repair and replay-based grasp checks.
- cuRobo expert picks and an isolated visual controller for the supported transfer task.
- Three-camera rendering, episode review and SuperManip export for validated trajectories.
- Opt-in [inference client](docs/inference.md) for remote expert annotation and simulator Teacher control.

## In progress

- Large-scale coverage, near-duplicate detection, and automated recovery for scene variants.
- Grounded task instructions, arm selection and trajectory validation across batches.
- Dataset-wide quality gates, grouping and leakage checks for SFT data.

## Planned

- Resumable distributed production and large-cohort validation.
- Task-specific retargeting of demonstrated motion to physically validated X5 executions.
- Visual feedback supervision, coordinated bimanual manipulation and recovery.

## Under consideration

- Investigate texture flicker in rendered trajectory videos and blurry first frames. Compare static details across consecutive frames in all three cameras, and check the decision images used for SFT separately from supplemental playback frames.
