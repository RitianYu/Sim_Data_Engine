---
name: r2s-expert
description: 从已验收场景，按任务和抓取区域生成 cuRobo 候选，保留真值使用边界与失败证据。
---

读取 docs/grasp.md。在 scene 已签收且明确为专家模式时使用。先核对目标 ID、夹持区域、物理代理、目标容器或指定落点。用 motion candidates 做预检。预检通过不代表已经抓住。相同资产在本地坐标下复用，变换来自本次场景静置末帧。不要凭视觉造出实际不存在的接触面。
按 examples/trajectory.json 将需求写为工单。用 agent plan 检查，agent build --gpus 指定空闲卡对。默认直接路线，用户指定的策略和条件不得静默更改。候选不足时在新目录补测其他角度、区域或策略。改布局需要获得用户授权并重新执行 scene 验收。工单在独立重放验收后自动生成 Blender 三路图。指定 Isaac 时显式使用 --renderer isaac。完成后读 r2s-verify。
