---
name: r2s-physics
description: 校验 Real2Sim 原生 X5、独立支架、静置接触、关节探针、容器及相机标定，签收 scene。
---

核对 work/audit/{monitor,log,exit,complete.json}。确认第一步、1500 步、双臂探针、容器探针、Path Tracing 五幅图和退出码。检查 support.json 的独立安装板和净空、scene/settle/validation.json 的 static、ik、pixels、fk、mount。校验使用实际关节反馈和三机矩阵，测量帧在 scene/settle/frames.npz。阈值见 docs/harness.md。
若只设置 Pick 用途，查看 pick_inventory.json、每个候选的 head 像素、两点 IK、掌指净空和拒绝原因。滑轨另查 900 步闭合与复位探针，区分静置、机构探针和机器人操作。
完成看图后才 review。运行 ./r2s.sh agent verify RUN 核实 release.json、证据与父级。scene 终点无动作或数据集要求。若失败走 r2s-repair。

交付新基准另执行 `./r2s.sh agent verify RUN --baseline`，单独报告基准验收和静态物理结果。
