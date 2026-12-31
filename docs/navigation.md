# Habitat-Sim 导航场景

Habitat 导航使用现有的文字、实拍、标定多视角和仅参考环境的视频输入，先制作并签收静态 Blender 母场景，再导出米制导航空间。此接口面向静态室内导航，支持 RGB 和离散前进、转向，以及 NavMesh 可达性检查。当前终点为 scene 或 visual。

## 环境

保留安装手册中的独立 `SIM_PY` 和 `BLENDER`。另外准备 Linux headless Habitat-Sim 环境，例如按 [Habitat-Sim 官方安装说明](https://github.com/facebookresearch/habitat-sim/tree/v0.3.3#installation) 安装 0.3.3。

```bash
conda create -n real2sim-habitat python=3.9
conda install -n real2sim-habitat habitat-sim=0.3.3 headless -c conda-forge -c aihabitat
conda install -n real2sim-habitat pillow -c conda-forge
export R2S_HABITAT_PY=/absolute/path/to/envs/real2sim-habitat/bin/python
source env.sh
"$SIM_PY" -m pip install -r requirements-navigation.txt
./r2s.sh navigation doctor
```

本地已用 Blender 5.1.1 与 Python 3.12 的既有 Habitat-Sim 0.3.3 构建实测 GLB 导出、内嵌纹理、NavMesh 和 GPU RGB 控制探针。官方 Conda 安装示例需按部署平台重新验证。`R2S_HABITAT_PY` 可写入 `configs/environment.local.env`，不会加载 Isaac Sim。

## 从母场景派生

```bash
./r2s.sh agent route create scene --simulator habitat --reference text
```

按 [母场景流程](harness.md) 完成 `agent brief`、独立 Blender author.py、`agent render --draft` 和修订后的高质量 Cycles 渲染。用 `agent critique-form`、`agent review` 和 `agent verify` 签收母场景。保留实拍、素材许可、尺度证据和原始需求。导航房间需要明确可通行门洞、走廊及障碍物；场景应保持静态，移动本体由 Habitat agent 提供。材质使用 glTF 兼容的 PBR，程序化纹理、复杂节点和光照需预先烘焙到兼容材质，并在导出后查看结果。

当前 Habitat 使用默认静态场景着色，Blender 灯光不会随 GLB 导出。可以将 Cycles 漫反射光照和颜色烘焙到贴图，再绑定到 Principled BSDF 的 Base Color 并打包。Habitat 能加载这些内嵌贴图并呈现阴影与明暗变化，仍需独立检查采样噪声、曝光、纹理清晰度和色彩映射差异。

复制 [导航配置示例](../examples/navigation.json)，根据实际布局调整 agent 尺寸、相机分辨率、视场、动作幅度、最大跨越高度和坡度，并逐个列出必须连通的起终点。点为 Habitat 世界坐标中的 agent 脚底位置（米），Y 向上，负 Z 向前。Blender 点 `(x, y, z)` 变为 Habitat `(x, z, -y)`。场景单位必须为一米。`resolution` 按 `[height, width]` 排列。`snap_tolerance_m` 限制点到 NavMesh 的三维偏移。`navmesh_clearance_margin_m` 默认 0.05，在规划时加到实际 Agent 半径上。实际控制和独立碰撞体仍使用原始半径。NavMesh 的水平与垂直体素尺寸为 0.05 m，轮廓简化误差为 0.25 个体素。每条路线需找到可达路径并通过完整的原生控制回放。由于最短路径拐点可能位于网格边界，检查器在必要时选择距拐点至多约 0.05 m 的内部点，保留原始最短路径与实际执行路径。

## 碰撞检查

`navigation build` 和 `navigation probe` 均自动执行以下检查，有未处理的碰撞便停止签收。

- 静态几何检查读取实际导出的 GLB，应用完整节点变换，用 FCL 检测不同网格节点的表面交叉和闭合实体包容，闭合实体再用 Manifold 计算实际重叠体积。轴向接触容差为 1 mm，闭合体积容差为 1 mm³。约定的墙体结构搭接或其他有意连接可在 `allowed_overlaps` 中以两个精确 GLB 节点名称及具体原因登记，例如 `{"objects":["North","West"],"reason":"墙角结构搭接"}`。所有交叉和登记均保留在检查报告中，独立审图时核对登记理由及场景实际结构。未闭合网格的表面接触采用保守判定；单一合并网格内部的自相交、无节点身份的部件以及无法判断实体内外的开放网格仍需检查源工程。
- NavMesh 三维净空检查从重新加载的原生导航网格取得全部岛屿的三角面。用实际 Agent 的半径、高度构造外接 32 边形圆柱，在每个三角面连续扫掠，并对 GLB 三角网格进行独立相交检查。该检查覆盖面内所有脚底位置。底部保留 5 mm 接触容差。楼梯、斜坡和低矮台阶有可能被这一保守模型拒绝，检查报告保留碰撞节点及三角面坐标。
- 整条路线用 Habitat 原生 `Agent.act` 回放每次移动和转向，保存动作量、动作前后实测位姿与碰撞反馈，直到到达指定终点。检查时的动作幅度可小于配置的最大值以精确验证拐点及末段。初始就位后无位置重设。独立检查器对计划路径的每条线段和实际前进线段连续扫掠，登记的静态搭接不豁免 Agent 碰撞。此处是静态导航场景检查，完整训练任务仍需按独立任务协议执行和验收。

```bash
./r2s.sh navigation build "$MASTER" navigation.json --output exp_output/nav-room-001 --gpu 0
./r2s.sh agent critique-form exp_output/nav-room-001 > exp_output/nav-room-001-critique.json
# 独立审图者检查 rgb 下全部原始图像、原始要求和母场景后填写评审表。
./r2s.sh agent review exp_output/nav-room-001 --decision accept --note '独立审图通过' --critique exp_output/nav-room-001-critique.json
./r2s.sh agent verify exp_output/nav-room-001
```

验收目录包含以下文件。

- `scene.glb` 内嵌网格、UV、兼容材质与贴图。
- `scene.stage_config.json` 指定 Y-up、米制的渲染和碰撞网格及导航文件。使用 Habitat `SimulatorConfiguration.scene_id` 加载此配置文件，避免默认 MP3D 坐标转换。
- `scene.navmesh` 根据指定 agent 尺寸从静态碰撞几何计算，并在新 Simulator 中重新加载。
- `navmesh_geometry.npz` 保存重新加载所得的全部三角面，供独立净空检查使用。
- `config.json` 和 `navigation_checks.json` 保存 agent 参数、NavMesh 面积、最短路径、计划路径和逐动作实际回放记录。`rgb` 保存起点、第一步后及实际到达终点并转向后的 RGB。
- `collision_checks.json` 保存独立静态几何检查、全 NavMesh 三角面净空检查、路线扫掠及交叉位置。未生成碰撞审计的历史运行需通过新目录重建才能取得当前导航场景签收。
- NavMesh、最短路径、位姿和相机参数属于场景检查证据，后续视觉策略只能使用其协议允许的观测。
- `navigation.json`、`checks.json`、`assessment.json`、`release.json` 和 `status.json` 记录母场景来源、哈希、视觉签收及状态。原始检查日志在 `work/`，失败时保留并从新目录修订。

已经存在的 GLB 可用于单独测试硬件、导航接口和坐标约定。

```bash
./r2s.sh navigation probe room.glb navigation.json --output exp_output/nav-probe --gpu 0
```

该命令产生诊断状态，正式 scene 必须从签收母场景派生并独立审图。导航场景不含语义类别、可动刚体、Habitat-Lab episode 或训练数据。正式导航任务或数据仍需独立的任务成功和完整动作验证。真实光照效果取决于 PBR 转换和 Habitat 渲染能力，审图时需检查缺贴图、比例、材质和遮挡。
