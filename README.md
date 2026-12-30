# Real2Sim

**English** · [简体中文](README.zh-CN.md)

Real2Sim turns text prompts, multi-view captures and task demonstrations into editable Blender scenes.

## Three ways to start

Open the repository in Codex and try one of the prompts below. For photos or video, attach your files or give Codex their paths.

### 1. Text prompt

> Set up an oak desk by a window with a brass lamp, a few old books and a tin of mints. Have the robot move the tin with its right arm. Show the view from its head and both wrists.

[![A robot moves a tin on a sunlit desk, seen from the head and both wrists.](docs/media/desk.webp)](docs/media/desk.mp4)

**Head · Left wrist · Right wrist** — Three synchronized views of the same motion verified in Isaac Sim. [Watch the video (MP4)](docs/media/desk.mp4)

### 2. Multi-view photos or a walkthrough video

> Recreate this kitchen and dining area from the photos. Render it from the original camera positions, then move in for a closer look at the table.

[![Four views of the dining area, each paired with a Blender render from the same camera position.](docs/media/kitchen.webp)](docs/media/kitchen.mp4)

**Left — ARKitScenes photo · Right — Blender render**

This example uses ten photos with camera intrinsics and poses. Depth is optional. With uncalibrated photos or video, the camera positions and scale are estimates. [Watch the Blender walkthrough (MP4)](docs/media/kitchen.mp4)

### 3. Demonstration video

> Recreate the workbench and the robot’s movements as it puts the brushes in the tray. Keep the timing of the original video and show both versions side by side.

[![The recorded robot demonstration on the left plays in sync with the Blender recreation on the right.](docs/media/workbench.webp)](docs/media/workbench.mp4)

**Left — Original RGB video · Right — Blender replay**

You can use footage of a robot or a person’s hands. Robot joint logs are optional. Here the motion was estimated from video alone. It has not been validated as an executable robot trajectory. [Watch the comparison (MP4)](docs/media/workbench.mp4)

## How it works

![All three inputs feed a shared Blender modeling and visual review loop. Demonstrations can be replayed in sync with the source. Robot tasks require separate execution and replay checks in Isaac Sim before three-camera rendering.](docs/media/pipeline.svg)

[Architecture](docs/architecture.md) · [Scene creation and review](docs/harness.md) · [Camera calibration](docs/arkitscenes.md) · [Demonstrations](docs/demonstration.md) · [Trajectory rendering](docs/trajectory-rendering.md)

## Quick setup

From the repository root, install the command-line tools and list the available commands.

```bash
conda create -n real2sim python=3.12
conda activate real2sim
export SIM_PY="$CONDA_PREFIX/bin/python"
"$SIM_PY" -m pip install -r requirements.txt
./r2s.sh agent tools
```

Configure [local paths](configs/environment.example.env) for Blender and the camera runtime before rendering. Robot tasks also require Isaac Sim and the X5 assets. The [installation guide](docs/installation.md) and [more examples](docs/usage.md) are in Chinese.

For indoor navigation, an approved Blender room can also be exported as a Habitat-Sim scene with a NavMesh, configurable agent and native RGB inspection. Start with `./r2s.sh agent route create scene --simulator habitat`. See the [Habitat navigation guide](docs/navigation.md).

## Acknowledgments

Thanks to the team behind [Visual Turing Test](https://github.com/wenhaochai/visual-turing-test).
