# External resources and rights

The repository provides tools for working with separately provisioned resources. It does not distribute robot assets, simulator packages, model weights, the reference Pick library or training trajectories.

| Resource | Use | What the operator must supply |
| --- | --- | --- |
| [Blender](https://www.blender.org/about/license/) | Authoring and preview | An installed Blender with its own Python |
| [Isaac Sim](https://docs.isaacsim.omniverse.nvidia.com/) and Isaac Lab | Simulation, USD tools and path tracing | An authorized compatible installation and acceptance of the applicable terms |
| [cuRobo](https://github.com/NVlabs/curobo) and RoboDojo | Expert planning, robot and calibration | The compatible planner, benchmark dependencies and licensed X5 package |
| SimReady, texture libraries and other online sources | Optional scene components | Review each asset license, attribution, derivatives and redistribution conditions |
| SuperManip and Qwen processor | Optional SFT validation | A compatible processor environment, tokenizer and local checkpoint with appropriate permissions |

Keep provenance and permission records with each asset. Check rights again before sharing scenes, renderings or datasets. A successful simulation or a download URL does not establish redistribution rights.

## Calibrated room review

The [Visual Turing Test](https://github.com/wenhaochai/visual-turing-test) camera and Cycles settings are adapted from the submission identified in [ORIGIN.txt](third_party/vtt/ORIGIN.txt) under the included [MIT license](third_party/vtt/LICENSE). Static images retain the source aspect ratio. The X5 trajectory adapter preserves the calibrated pinhole grid at native resolution and varies the sensor seed by timestamp and camera. Install OpenCV in the configured camera runtime. The ARKitScenes adapter reads operator-provided data. The README shows a small selection of paired previews. It does not include raw captures, scans, editable room models or material libraries.

## README previews

- The dining area comparison pairs four resized frames from [Apple ARKitScenes](https://github.com/apple/ARKitScenes), sequence `44358263`, with independent Blender renders. See the [upstream license](https://github.com/apple/ARKitScenes/blob/main/LICENSE).
- The workbench comparison includes compressed footage from a private robot demonstration, used with permission for this repository. Check with the owner before sharing it elsewhere.
