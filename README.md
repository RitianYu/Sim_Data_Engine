# Real2Sim

用文字、实拍或一段操作视频，在 Blender 中制作可编辑的三维场景。需要机器人实际执行任务时，再用 Isaac Sim 检查工位、执行控制并独立重放。已验证的 X5 轨迹可以导出头部和双腕的同步视频。

[安装](docs/installation.md) · [三类输入](#三类输入) · [已验证样例](#已验证样例) · [Agentic Harness](#agentic-harness) · [实测轨迹](#pick-基准场景库) · [模块速查](#模块速查) · [更多示例](docs/usage.md)

## 开始使用

**用 Codex 制作场景**　打开本仓库，从下面选一句需求，附上你的素材路径和交付目标。Codex 会阅读 [AGENTS.md](AGENTS.md) 与 [OWNER.md](OWNER.md)，整理参考、编写 Blender 建模脚本、审图并迭代。CLI 负责处理素材、渲染、检查证据和导出结果。运行一条输入命令只会生成参考包。

**先试命令行**　从仓库根目录执行。以下步骤可在没有 GPU 和私有场景库的情况下查看工具和流程。

```bash
conda create -n sim-real2sim python=3.12
conda activate sim-real2sim
export SIM_PY="$CONDA_PREFIX/bin/python"
"$SIM_PY" -m pip install -r requirements.txt
./r2s.sh agent tools
./r2s.sh agent route create visual --input-mode demonstration --reference photos
```

完整制作需要配置 [Blender、相机运行环境和资源路径](docs/installation.md)。工位与操作验证还依赖兼容的 Isaac Sim 和 X5 资源，用 `agent doctor` 检查。仓库不分发私有数据、仿真器或模型权重，外部模型默认关闭。

## 三类输入

| 你手里的材料 | 交付目标 | 从这里开始 |
| --- | --- | --- |
| 纯文字 | 由作者找实拍，设计房间和工作区 | [文字工单](examples/rooms/text.json) · [实拍目录](examples/rooms/catalog.json) |
| 照片或环境视频 | 还原外观与布局，有标定时逐机位对照 | [标定视图](examples/rooms/views.json) · [照片](examples/rooms/photos.json) · [环境视频](examples/rooms/tour.json) |
| 机器人或人手操作视频 | 在原机位复刻场景、动作与物体变化，标注可选 | [示范流程](docs/demonstration.md) · [带标注的工位示例](examples/robot_demo.json) |

视频里有机械臂时，按目标选入口。只还原环境就走第二类。要保留手臂、手或物体的动作就走第三类。

每次创建独立的工作目录。示例假定你把所选模板和自己的素材放在该目录，按 JSON 所在位置填写相对路径及实际来源与许可。

```bash
mkdir -p exp_output
JOB=$(mktemp -d "$PWD/exp_output/input-XXXXXXXX") || exit 1
```

### 1. 纯文本 Prompt

> 做一张窗边橡木阅读桌，保留日光、窗帘、旧书、台灯和薄荷糖罐。为双臂留出操作空间，验收工位后让右臂移动罐子，交付实测轨迹和三路视频。

用户只需给描述。作者检索有许可的实景与材质细节照片，核对尺度、物体和光照后填写目录。命令按目录检索。接着按[制作与审图步骤](docs/harness.md#基准场景逐项对照)建模。

```bash
./r2s.sh agent brief --request "$JOB/text.json" --catalog "$JOB/catalog.json" --output "$JOB/author"
```

### 2. 多视角图像或视频

> 根据这组餐厨间照片、相机内参和位姿复刻房间。对照每个原机位，补拍一张全景和一张材质特写。通过后在餐桌旁派生一个 X5 工位。

**有标定**　提供重叠的 RGB、内参和可换算到米的相机位姿。深度可选。用[视图清单](examples/rooms/views.json)和[标定工单](examples/rooms/posed.json)准备文件。深度、点云和扫描数据用于测量。几何独立建模，详见[标定输入与 ARKitScenes](docs/arkitscenes.md)。

```bash
./r2s.sh scan ingest "$JOB/views.json" "$JOB/capture"
./r2s.sh agent brief --request "$JOB/posed.json" --output "$JOB/author"
```

**无标定**　给照片或绕房间拍摄的一段视频，选择下方对应的一行。工具可自动抽取视频帧。构图、材质和遮挡由实拍约束，尺度和相机位置仍需估计。

```bash
./r2s.sh agent brief --request "$JOB/photos.json" --output "$JOB/from-photos"
./r2s.sh agent brief --request "$JOB/tour.json" --output "$JOB/from-video"
```

### 3. 操作示范 Demonstration

> 只有这段双臂整理工具的 RGB 视频。复刻房间、机械臂、画刷与胶带的运动。保留抓取过程和遮挡，给我可编辑工程、新机位，以及能同步逐帧比较原片和复刻效果的网页。

```bash
./r2s.sh agent demo "$JOB/robot.mp4" --output "$JOB/source"
./r2s.sh agent verify "$JOB/source"
```

人手视频加 `--demonstrator human`。有时间戳或关节记录时可传 `--annotations FILE ...`。标注需另外核对时钟和坐标系。按[从参考包到同步网页](docs/demonstration.md)完成制作。保留完整 `source` 目录，单独取出其中的照片会丢失动作时钟。

单目视频能约束可见运动。遮挡、深度和关节角可能有多个解。复刻视频通过视觉评审后仍需任务适配、物理实测和独立重放才能作为机器人轨迹交付。

## 已验证样例

| 输入与样例 | 观察重点 | 已检查的范围 |
| --- | --- | --- |
| 文本 · 窗边书桌 | 窗光、书脊、右臂移动薄荷糖罐 | 房间、工位、抓放与重放、66 组三机图 |
| 多视角 · 餐厨间 | 四张标定 RGB，无深度，左臂移动茶罐 | 房间、工位、抓放与重放、68 组三机图 |
| 单目 RGB · 教室 | 移动双臂绕桌、接近椅背、调整网椅 | 692 帧，原机位与新视角的视觉复刻 |
| 单目 RGB · 工具台 | 两把画刷落盘和胶带叠放 | 245 帧，原机位与新视角的视觉复刻 |
| 标注输入 · S082 咖啡台 | 左臂移动肉桂瓶 | 原仿真轨迹通过实测与重放。作为示范输入时只验了工单 |

查看[场景运镜、三机回放和示范对照](docs/showcase.md)。视频与交互网页由独立的样例包提供。有授权的读者可下载离线包或连接本机样例服务。克隆仓库只会得到代码、文档和模板。

## Agentic Harness

```mermaid
flowchart TD
  T[文字与授权实拍] --> B[统一参考包与设计清单]
  P[多视角照片或环境视频] --> B
  D[操作视频与可选标注] --> B
  B --> C[建模、材质、布光、Cycles 草稿与修订]
  C --> V{独立逐图验收}
  V -->|退回| C
  V -->|通过| M[冻结母场景]
  M -->|示范复刻| R[按原片时钟渲染]
  R --> Q{成片独立复审}
  Q -->|退回| C
  Q -->|通过| W[同步网页与拟合轨迹]
  M -->|静态环境| X[派生 X5 工位]
  A[复用或改造已签收工位] --> X
  X --> S[Isaac Sim 静置、可达性与三机检查]
  S --> F[支持的任务与规划器]
  F --> G[PhysX 执行与独立重放]
  G --> H[专家三路渲染或保留在线决策观测]
  H --> I[可选标注、复核和训练数据导出]
```

三个入口共用[视觉标准](docs/visual-brief.md)。逐张检查几何、材质、光照、布局、细节、成像和背景。独立审图者核对全部必需项、参考机位和新增广角、特写。任一项失败都要在新目录修订。示范成片另查原片时钟、动作事件、遮挡与连续性。程序验证证据和签收记录，视觉判断由评审者完成。

| 目标 | 执行与复查 |
| --- | --- |
| 可编辑场景 `visual` | `agent render` 先出草稿，修订后独立填写 `critique-form`，使用 `review` 和 `verify` 验收 |
| 示范回放 `replay` | 属于视觉交付。`demo-render` 和 `demo-fit` 绑定母场景与原片，成片复审后 `demo-report` 导出网页 |
| 仿真工位 `scene` | 从静态房间派生工位，或复用验收库。检查静置、可达性、原生相机与操作物。原片机器人的重定向需专门适配 |
| 实测轨迹 `trajectory` | 独立验证操作与重放。专家使用 Blender 渲染头部和双腕，也可选 Isaac Sim。在线策略保留实际决策图 |
| 训练数据 `dataset` | 绑定同一条实测轨迹和图像，再做标注、审阅与导出 |

运行 `./r2s.sh agent status RUN` 查看进度和退回原因。`agent verify RUN` 复查已交付数据。只有已验收的基准工位才能使用 `--baseline`。详见[执行手册](docs/harness.md)和[输入契约](docs/inputs.md)。

### Pick 基准场景库

先从[正式库](docs/library.md)选已验证的目标和手臂。以下[专家工单](examples/trajectory.json)使用书房窗台 `library:pick100_S011` 的 `feed`，右臂抓起并保持，生成 **1 条**轨迹。执行前检查空闲 GPU。使用已签收工位时可直接从此开始。

```bash
mkdir -p exp_output
JOB=$(mktemp -d "$PWD/exp_output/request-XXXXXXXX") || exit 1
./r2s.sh agent plan examples/trajectory.json
./r2s.sh agent build examples/trajectory.json --gpus 0 1 --output "$JOB/order"
./r2s.sh agent status "$JOB/order"
./r2s.sh agent verify "$JOB/order"
./r2s.sh agent trajectory-videos "$JOB/order/rgb" --output "$JOB/videos"
```

要用同一条已验收轨迹对照 Isaac Sim，可单独重渲。此步骤不重跑规划或物理。只有 USD 或缺少可编辑物体时，请在首次 build 显式指定 `--renderer isaac`。

```bash
./r2s.sh agent render-trajectory "$JOB/order" --renderer isaac --gpus 1 --output "$JOB/isaac"
./r2s.sh agent verify "$JOB/isaac"
```

## 模块速查

| 入口 | 职责 | 从这里开始 |
| --- | --- | --- |
| `agent` | 路由、视觉资料、建模迭代、工位装配、验收与轨迹工单 | [完整制作流程](docs/harness.md) · [三路渲染](docs/trajectory-rendering.md) |
| `scan` | 整理内参和位姿，导入 RGB 与可选深度，复现相机、对照几何 | [标定输入](docs/arkitscenes.md) |
| `library` | 查已签收资产、支持面和可用抓姿 | [正式库](docs/library.md) · [改造与增广](docs/variants.md) |
| `motion` | 生成专家候选、执行在线策略、保存反馈、独立回放 | [抓放工单](docs/grasp.md) · [执行与回放](docs/motion.md) |
| `inference` | 准备隔离队列，对接授权模型客户端 | [推理流程](docs/inference.md) |
| `labels` | 绑定专家或在线观测，封存标注、审阅并验证 SFT | [标注与导出](docs/labels.md) |
| `photo` | 对冻结场景做同机位视觉对照 | [成像对照](docs/photo.md) |
| `diagnose` | 核查碰撞体、夹爪接触与几何一致性 | [诊断工具](docs/geometry.md) |
| `recipe` | 显式复现历史桌装模板 | [配方与边界](docs/recipes.md) |

通用专家支持单侧手臂抓起、放入容器和放到桌面，另一臂保持。独立 GPT 闭环目前限已适配的苹果换碗任务。多机位和双臂观测不代表任意双臂协作都已实现。

[架构与代码分工](docs/architecture.md) · [输入契约](docs/inputs.md) · [机器人与相机](docs/x5.md) · [控制协议](docs/protocol.md) · [开发计划](ROADMAP.md) · [第三方资源](THIRD_PARTY.md)
