---
name: r2s-verify
description: 按实际动作回放确认接触、稳定与任务交付，区分诊断、成功和多样性。
---

检查第一步、全部闭环反馈以及时间与传感器同步。单条用 motion replay 和 motion verify --replay，批次用 motion compare，已发布的轨迹工单用 agent verify 重新计算。核查任务目标、相同初态和真实夹持。pick 验收抬升与持续夹持，place_in 验收容器内稳定接触，place_on 验收桌面支撑和目标区域。仅有 reproduced 不能算成功。记录提前停止、控制误差、任务失败和门槛附近的情况。
按 docs/trajectory-rendering.md 检查新工单的 rgb/status.json 与整单 agent verify。核对全部三机帧、时钟、标定、实测位姿与后端，不允许缺失后切换。仅交付 task_verified 为真且满足用户要求的轨迹。数量不足标为 shortfall，先看 status.json 和失败阶段再补测。用户只需 trajectory 时停止，不进入标注或导出。

新视觉标准使用 docs/visual-brief.md。核对独立签收与各阶段 verify 输出。visual 只验母场景，scene 需再通过原生相机验收。新基准必须 verify --baseline。
