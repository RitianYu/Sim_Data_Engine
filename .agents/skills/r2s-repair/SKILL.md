---
name: r2s-repair
description: 诊断 Real2Sim 失败、恢复中断、修订视觉或物理错误，保留失败记录并重新验收。
---

先 agent status、history.jsonl、运行进程与 work/audit/monitor。仍在运行时跟踪已有工作，不重复启动。review_required 可直接复核。scene 先 verify。error、rejected 或已中断的构建保留原目录。
从第一处失败定位，建模查 work/world.log，IK 和放置查预筛及多边形，碰撞查 contacts.npz 和视觉代理，传感器查标定、固定锚与帧，渲染查 GPU 日志与资源。只改导致失败的因素并使用新目录。不得降低门限、手改证据或直接改父级。连续失败需报告真实阻塞与已验证部分。
