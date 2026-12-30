---
name: r2s-navigation
description: 从已签收的静态 Blender 母场景派生 Habitat-Sim 导航空间并检查 NavMesh 和原生 RGB。
---

适用于明确指定 Habitat 的静态导航场景。读取 docs/navigation.md、docs/visual-brief.md 和 docs/asset-sourcing.md。复用 agent brief、真实参考、资产检索及独立作者的 Blender 母场景流程。对走廊、门洞、台阶、障碍物、家具和房间连通性分别核对尺度，保留素材许可。先签收 Cycles 母场景，再运行 navigation build。visual 终点在母场景签收后停止。

用 navigation doctor 确认独立运行时。按照实际 agent 尺寸和视野设置配置，指定所有必须连通的起终点。用 Habitat Y-up 米制坐标，保持 stage_config 的轴定义。检查重载 NavMesh、真实 forward 反馈和不同位置原生 RGB。独立审图者签收全部导航图像，并通过 agent verify 复验。诊断、拒收与失败目录保留，修订使用新目录。场景验收不代表完整导航任务成功。
