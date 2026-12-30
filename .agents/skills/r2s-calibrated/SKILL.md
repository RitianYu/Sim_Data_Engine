---
name: r2s-calibrated
description: Prepare pose-aligned reference views for a metric scene.
---

Read docs/arkitscenes.md. Import calibrated RGB via scan ingest or prepare native ARKitScenes evidence. Use only in-room observations. Check image orientation, metric scale, intrinsics, overlap and parallax. Record all seen images. Never expose held-out photographs to the author before freezing the scene. If revised using these images, create a new brief with seen_all enabled. No synthetic depth scores for missing frames.

Use agent brief on the prepared capture. Match the measured cameras, check geometry in metres and prioritize correction of the weakest view. Keep calibration out of policy inputs.
