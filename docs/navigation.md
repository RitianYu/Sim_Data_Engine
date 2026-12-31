# Habitat-Sim 导航场景

Habitat 导航使用现有的文字、实拍、标定多视角和仅参考环境的视频输入，先制作并签收静态 Blender 母场景，再导出米制导航空间。此接口面向静态室内导航，支持 RGB 和离散前进、转向，以及 NavMesh 可达性检查。当前终点为 scene 或 visual。

## 环境

保留安装手册中的独立 `SIM_PY` 和 `BLENDER`。另外准备 Linux headless Habitat-Sim 环境，例如按 [Habitat-Sim 官方安装说明](https://github.com/facebookresearch/habitat-sim/tree/v0.3.3#installation) 安装 0.3.3。

```bash
conda create -n real2sim-habitat python=3.9
conda install -n real2sim-habitat habitat-sim=0.3.3 headless -c conda-forge -c aihabitat
conda install -n real2sim-habitat pillow -c conda-forge
export R2S_HABITAT_PY=/absolute/path/to/envs/real2sim-habitat/bin/python
./r2s.sh navigation doctor
```

本地已用 Blender 5.1.1 与 Python 3.12 的既有 Habitat-Sim 0.3.3 构建实测 GLB 导出、内嵌纹理、NavMesh 和 GPU RGB 控制探针。官方 Conda 安装示例需按部署平台重新验证。`R2S_HABITAT_PY` 可写入 `configs/environment.local.env`，不会加载 Isaac Sim。

## 从母场景派生

```bash
./r2s.sh agent route create scene --simulator habitat --reference text
```

按 [母场景流程](harness.md) 完成 `agent brief`、独立 Blender author.py、`agent render --draft` 和修订后的高质量 Cycles 渲染。用 `agent critique-form`、`agent review` 和 `agent verify` 签收母场景。保留实拍、素材许可、尺度证据和原始需求。导航房间需要明确可通行门洞、走廊及障碍物；场景应保持静态，移动本体由 Habitat agent 提供。材质使用 glTF 兼容的 PBR，程序化纹理、复杂节点和光照需预先烘焙到兼容材质，并在导出后查看结果。

当前 Habitat 使用默认静态场景着色，Blender 灯光不会随 GLB 导出。可以将 Cycles 漫反射光照和颜色烘焙到贴图，再绑定到 Principled BSDF 的 Base Color 并打包。Habitat 能加载这些内嵌贴图并呈现阴影与明暗变化，仍需独立检查采样噪声、曝光、纹理清晰度和色彩映射差异。

复制 [导航配置示例](../examples/navigation.json)，根据实际布局调整 agent 尺寸、相机分辨率、视场、动作幅度、最大跨越高度和坡度，并逐个列出必须连通的起终点。点为 Habitat 世界坐标中的 agent 脚底位置（米），Y 向上，负 Z 向前。Blender 点 `(x, y, z)` 变为 Habitat `(x, z, -y)`。场景单位必须为一米。`resolution` 按 `[height, width]` 排列。`snap_tolerance_m` 限制点到 NavMesh 的三维偏移。每条路线必须存在有限、足够长的最短路径，并通过起点前进一步的实际控制与成像。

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
- `config.json` 和 `navigation_checks.json` 保存 agent 参数、NavMesh 面积、每条路线的测量位姿、规划距离、路径点与实际动作反馈。`rgb` 保存起点、一步后及目标位置的 RGB，目标位置为静态检查视图。
- NavMesh、最短路径、位姿和相机参数属于场景检查证据，后续视觉策略只能使用其协议允许的观测。
- `navigation.json`、`checks.json`、`assessment.json`、`release.json` 和 `status.json` 记录母场景来源、哈希、视觉签收及状态。原始检查日志在 `work/`，失败时保留并从新目录修订。

已经存在的 GLB 可用于单独测试硬件、导航接口和坐标约定。

```bash
./r2s.sh navigation probe room.glb navigation.json --output exp_output/nav-probe --gpu 0
```

该命令产生诊断状态，正式 scene 必须从签收母场景派生并独立审图。导航场景不含语义类别、可动刚体、Habitat-Lab episode、任务 rollout 或训练数据。当前控制检查只执行每条路线的第一步。正式导航任务或数据仍需独立的任务成功和完整动作验证。真实光照效果取决于 PBR 转换和 Habitat 渲染能力，审图时需检查缺贴图、比例、材质和遮挡。
