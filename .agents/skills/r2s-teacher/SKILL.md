---
name: r2s-teacher
description: 隔离 GPT 的三路视觉闭环操作，确保正式决策不见特权信息。
---

阅读 docs/protocol.md 和 docs/motion.md。仅适用于明确确认 GPT 规划且任务已支持的情况，当前原生任务为 apple_transfer。必须有独立 Teacher 的授权。用 motion run --planner gpt --teacher-port 配置隔离接口。不要自行开会话。用户授权 API 闭环时按 r2s-inference 配置独立客户端，仅通过指定模拟器的回环接口操作。决策只接收允许的三路图像、Base 双臂状态、夹爪、历史与任务。禁止读取标定、深度、仿真真值、专家命令、物理判定和未来观测。动作和可见说明同时提交，不事后补写。失败保留记录。
