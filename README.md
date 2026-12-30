# Real2Sim

**Active development · 0.1.0 release candidate**　[安装](docs/installation.md) · [能力与计划](ROADMAP.md) · [第三方资源](THIRD_PARTY.md)
[冻结场景的同机位视觉升级与对照](docs/photo.md) · [真实三维数据集与多视角 RGB 输入](docs/arkitscenes.md)


从文字、图像、视频、带内参与位姿的实拍或单段 RGB 操作示范出发，构建可复验的机器人场景、实测轨迹与训练数据。Agent 理解需求、制作资产和审阅画面，工具负责执行、校验和留档。工作目录与数据保留在执行主机。

第一次使用？从 [Using Real2Sim with Codex](#using-real2sim-with-codex) 复制一条指令开始。项目提供代码和工单示例。执行仿真需要自行配置兼容的 Isaac Sim 环境及已签收的 X5 资产，示例库与模型权重不随代码分发。

```bash
./r2s.sh --help
# 按安装手册准备独立 Python 环境后，可先试用无需 GPU 的命令
./r2s.sh agent tools
./r2s.sh agent route adapt scene
```

**新会话**先读 [AGENTS.md](AGENTS.md) 与 [OWNER.md](OWNER.md)。用户只需描述任务和需要的交付物。Agent 按路由读取相关 Skill，选择已支持的工单。外部生成或感知模型默认关闭。

```mermaid
flowchart LR
  A[需求与证据] --> B{新建或复用}
  B --> J[查已验收库并联网检索模型与 PBR]
  J --> C[复用或 Blender 自制与视觉检查]
  B --> D[已验收场景与布局改造]
  C --> E[Isaac Sim 组装与静态验收]
  D --> E
  E --> F[cuRobo 专家或独立 GPT]
  F --> G[PhysX 执行与独立重放]
  G --> H[专家轨迹三路渲染，默认 Blender]
  G --> K[在线策略保留实际决策图]
  H --> L[按需标注与审阅]
  K --> L
  L --> I[SuperManip 格式检查与发布]
```

## Using Real2Sim with Codex

在 Codex 中打开 Real2Sim 仓库，把下面的示例发到聊天框即可。通过 SSH 工作时，第一句写明主机和仓库路径。Codex 负责选择工具、编写工单、执行并检查结果。你无需写 JSON 或指定 Skill。

[先做场景](#先做场景再决定操作) · [查库与新建](#查库与新建) · [改造与增广](#改造与增广) · [生成轨迹](#生成轨迹) · [导出训练数据](#导出训练数据) · [继续上次任务](#继续上次任务)

### 统一的场景制作入口

[完整操作示例](docs/harness.md#基准场景逐项对照)覆盖两条常用路径。只给文字时，Agent 先找有许可的实景与局部照片。给出多张 RGB 和各自的内参、米制位姿时，Agent 在原机位逐一对照，深度可选。也能使用未标定照片指导构图。默认从空场景制作几何，扫描资产仅作测量参考。先独立验收 Cycles 母场景，再由此派生 X5 工位，最后复查 Isaac Sim 实际三机原图。只需母场景时可停在 visual。

### 默认的资产选择

每个新基准都先[查询已验收库存并联网寻找模型与材质](docs/asset-sourcing.md)。Codex 对比实物比例、最近腕部视距下的细节和许可证，自动下载选中的资产到 执行主机。优先从零制作几何并复用高质量 PBR 贴图。你无需重复说明这些偏好。仅改变布局时复用原件。资产检索和下载不启动图像生成模型。

### 按真实照片制作场景

> 制作一个真实家庭里的白色哑光双开门冰箱。门打开，果蔬、蛋盒等陈设保持简单，把牛奶、酸奶、果酱和饮料罐放在冰箱内部两个不同层板上，保留 X5 固定基座，分别从上、下层近距离检查三个相机的画面。使用真实照片，用 Blender 独立建模并复用许可明确的 PBR 材质。独立检查全景和近景并修订，给我看 Isaac 的三机图和场景验收结果。只做 Pick 场景，暂不指定抓取目标。

默认使用 RoboDojo 官方 X5 本体与原装材质，使用实拍参考，关闭 GPT Image。需要概念图时可以明确提出“先用 GPT Image 生成参考图，等我确认后再制作”。每个新基准默认执行[Blender 制作与三机验收标准](docs/visual-brief.md)。你可以只描述需求，Codex 负责选实拍、制作、独立审图和修订。基准 scene 通过 `./r2s.sh agent verify RUN --baseline` 复验。每张视图、每个必需项和七个维度均须独立审阅通过，包含头部背景和逐物腕部证据。视觉结论，静态物理检查及动作结果分开报告。命令 `./r2s.sh agent brief` 可直接打印模板。仓库命令不会联网调用图像模型。

### 先做场景再决定操作

**第一次只交付场景。** 可以先看布局和三路视野，之后再决定是否需要机械臂动作。

```text
请在当前 Real2Sim 仓库中工作，先读 AGENTS.md 和 OWNER.md。
从 library:pick100_S011 的书房窗台出发，调整喷瓶 spray 的位置，
保持其他物体、机器人初态和相机不变。只做到 scene，暂不指定新操作。
验收后给我场景目录、静态检查结果，以及头部和左右腕部的三张图。
```

**看过场景后再要轨迹。** 同一会话可以说“刚才验收的场景”，新会话请给出完整目录。如果想一次完成，删去第一段的“只做到 scene，暂不指定新操作”，再合并两段。

```text
复用刚才验收的场景，不要重新建模或调整布局。用 cuRobo 让右臂抓起窗台上
的 feed 并稳定保持。根据当前布局重新检查可达性和接触。我要 1 条通过 PhysX 实测和独立重放的轨迹。
请给我轨迹目录和能逐步查看三路画面的回放。到 trajectory 为止。
```

**还没决定操作任务时，按需要的交付物选择起点。**

| 需求 | 现在需要指定操作吗？ |
| --- | --- |
| 设计房间和物体外观，交付 `visual` | 不需要。只描述空间、物体、风格和视角即可。 |
| 改造已有场景，交付 `scene` | 无需指定新操作。沿用原场景的任务信息做静态检查，不会执行抓放。 |
| 从零新建仿真场景，交付 `scene` | 只说“用于 Pick，先不选目标”即可。逐物体检查候选，不需要指定容器。需要固定放置任务时仍可给出目标和容器。 |
| 从已验收场景生成 `trajectory` | 此时指定实际操作、规划器和数量。具体操作还需通过物理验证。 |

换成自己的任务时，写清 **从哪里开始、改什么、保持什么、要几份、做到哪一步**。下文的 `〈…〉` 请换成 Codex 可读的实际路径。

### 查库与新建

**先看看有什么可用**

```text
列出可复用的场景 ID、支撑面和本地 NVIDIA 库里的苹果、碗资产。
我想做苹果换碗，请推荐一个起点，说明还缺什么。只做预检，不启动仿真或下载资产。
```

**单独制作可复用的支撑面**

```text
我需要一张圆形玻璃桌。先检查资产库，有可用版本就复用，否则按 glass_round
设计用 Blender 制作并入库。返回资产目录、桌面尺寸和预览方式，先不组装房间。
```

**按文字、图片或视频做视觉设计 · visual**

```text
用 Blender 做一个有午后侧光的书房。参考我附的照片布置窗户和书架，
参考〈桌面视频路径〉里的木纹和光照。桌上放一个橙色木块和一个蓝色托盘。
先不指定操作任务。检查机器人视角下的遮挡，调整后交付 Blender 工程、预览图和审图记录。只做 visual。
```

纯文字创作可以直接省去媒体引用。多份参考资料可以分别指定用途。需要合成参考图时请明确提出，Codex 会先确认工具是否可用，并标明合成来源。

**新建或改造 Pick 场景，暂时不选抓取目标 · scene**

```text
请并行设计两个尽可能接近实拍的 Pick 场景，一个是打开的冰箱，隔层上有多种饮料和食品，
另一个是带有电脑键盘和可滑动抽屉的办公桌。抽屉打开，里面放几件不同的办公用品。
不指定要抓哪个物体。看图检查材质、纹理尺度和自然光，再分别验收。
列出每个物体能否从头部看见、哪侧手臂可达、有哪些淘汰原因。做到 scene 即停。
```

也可以说“对 `library:pick100_S011` 原布局重新做 Pick 筛选”。[工单示例](examples/pick_scene.json)使用 `purpose` 指定用途。完整目录内的 `pick_inventory.json` 列出静态候选。可用 `agent report` 查看五个基础视角和可选的[多姿态审图](docs/harness.md#x5-外观与多姿态审图)，在头部画面定位每个物体。预检不证明能完成抓取。

**从零搭建可仿真的场景 · scene**

```text
新建一间日光工作室，使用自然边木桌。左边放一块 5 厘米见方的木块，
右边放一个 18 × 15 厘米的开口零件盘。后续任务是把木块放入盘中。
使用默认 X5 和独立支架，检查静置稳定性、可达性和三路视野。
只做到 scene，交付验收过的 USD 场景目录、三路图片和检查结果。
```

**使用真实三维重建数据集**时，可以直接交给 Agent 多张 RGB、逐帧内参和位姿。深度可选。用 `./r2s.sh scan ingest views.json exp_output/capture` 导入[统一清单](examples/rooms/views.json)。ARKitScenes 另有原生入口。参阅[制作流程](docs/arkitscenes.md)，用独立 Blender 脚本逐房制作，获取同机位对照网页、几何检查和两个 X5 派生工位。

**复刻真实操作示范**　可以只给一段 RGB 视频。Codex 识别机位与操作时序，制作可编辑场景并拟合可见动作。真机关节或 TCP 数据可选。移动底座和异构手臂可以做同机位视觉复刻，进入 X5 物理工单还需标定和任务适配器。

> 参考这段工具台视频重建场景和机器人动作，包括第一次没有夹稳的尝试。用网页同步展示原片与复刻，提供新视角和逐帧轨迹。标明哪些部分经过物理执行。

```bash
mkdir -p exp_output
JOB=$(mktemp -d "$PWD/exp_output/demo-XXXXXXXX") || exit 1
./r2s.sh agent demo /absolute/path/to/robot.mp4 --output "$JOB/source"
./r2s.sh agent verify "$JOB/source"
```

上面两步准备并核对证据。后续建模、连杆求解、接触检查和离线网页见[示范手册](docs/demonstration.md)。不需要输入视频时用[其他输入方式](docs/inputs.md)。

**已有真机标注时**，可以补充以下说明。

```text
这是真机示范，视频在〈视频路径〉，EEF 和夹爪标注在〈标注路径〉。
先核对时间戳、坐标系和任务适配器，告诉我能否参考这段动作生成轨迹。
如果暂时做不到，列出缺口，不要改用从零规划的轨迹。
```

### 改造与增广

> 从已签收的果盘场景做 10 个 Pick 变体，部分水果放入盘中。改变布局、初始双臂和夹爪、独立支架位置和高度、头相机安装角度及光照。每例检查静置、遮挡和三机原图，只到 scene。

使用 [Pick 多维增广指南](docs/variants.md) 的 `agent augment` 生成工单，选择是否分卡执行。用 `agent occlusion` 统计头相机中物体互遮和机械臂遮挡。每个实例单独审图和签收。

#### Pick 基准场景库

从 `$R2S_LIBRARY` 读取部署的正式库。以下为参考部署的示例，请按本地清单替换 ID、目标和操作臂。使用原装 RoboDojo X5、独立支架和三机标定。

```bash
source env.sh
head "$R2S_LIBRARY/collections/pick/scenes.tsv"
awk -F '\t' 'NR==1 || ($1=="S011" && $6=="pick_verified")' "$R2S_LIBRARY/collections/pick/objects.tsv"
./r2s.sh agent verify library:pick100_S011 --baseline
./r2s.sh agent plan examples/pick_scene.json
./r2s.sh agent plan examples/trajectory.json
```

在 `scenes.tsv` 查 `library_id`，直接填入场景工单的 `base` 或轨迹工单的 `scene`。编号不连续，保留原有 `pick100_` 与 `pick100b_` 前缀。两种 ID 都从同一份清单解析。按场景号关联 `objects.tsv`，只选择 `status=pick_verified` 的物体与对应 `arm`。标为 `static_only` 的实例仅通过场景级检查。

用 `./r2s.sh library verify` 完整复核正式库。已有控制与图像用于验收。制作 SFT 时另建轨迹工单，重新规划、验收与标注。见[抓姿复用与三机回放](docs/library.md)。

```text
检查 library:pick100_S011 的 feed 在当前布局下已验证的臂和局部抓姿。
用第 0 个 stored_grasp 重新生成 cuRobo Pick，并复验物理接触。不要生成 SFT。
```

```text
用 library:pick100_S026 的冰箱果蔬抽屉做 3 个变体。保持原装 X5 和三机，
只改果蔬布局。每个变体单独做静态验收，先到 scene。
```

```text
用 library:pick100b_S119 的高脚儿童椅弧形餐盘做 3 个变体。
保留餐盘边沿、锁定支架和三机标定，改变物品的朝向和分区，分别验收到 scene。
```

原布局复验可用 `./r2s.sh agent verify library:pick100_S026 --baseline`。改造工单使用 `base`、`surface: fixture` 和 `purpose: pick`。后续指定操作任务时，原场景的轨迹工单用 `scene` 引用库 ID，变体的轨迹工单引用各自已验收的目录。按新布局重新规划与回放。

#### 按配方制作或使用自己的场景

`lounge_sunroom_001` 是内置的客厅设计配方。苹果换碗等专用演示请先按[场景手册](docs/harness.md)制作并验收 [客厅工单](examples/sunroom.json)，再引用本次签收目录。

**换支撑面，保留房间和任务**

```text
沿用 lounge_sunroom_001 的阳光客厅，把操作面换成 L 形转角书桌。
保留苹果换碗任务和三台相机，允许调整两只碗和杯子的位置。
独立支架安装板调到离地 75 厘米并锁定。检查桌边和转角处的支撑，交付 1 个 scene。
```

**同一个房间生成多种布局**

```text
基于 library:pick100_S011 生成 3 个不同布局。固定窗台、机器人和相机，
只改变喷瓶和线团的位置、朝向。每个布局独立验收并给出同视角对比图。
报告实际通过数和失败原因，只交付 scene，不要求旧轨迹在新布局上成功。
```

### 生成轨迹

原生 X5 专家工单默认先在 Isaac Sim 完成物理执行与独立回放，再由 Blender Cycles 生成头部、左腕、右腕同步 RGB。用 `--renderer isaac` 可选 Isaac Sim Path Tracing。查看[三路轨迹渲染与视频导出](docs/trajectory-rendering.md)，包括如何复用同一次执行、核对 RGB 和单独导出 MP4。

**用 cuRobo 在同一初态生成不同抓法和路径**

```text
使用刚验收的苹果换碗场景目录，场景布局和 X5 初态完全相同。用 cuRobo 生成 2 条
左臂把苹果从水果碗放入空碗的轨迹。尽量改变抓取角度、接近方向和搬运路径。
逐条执行、独立重放并判重。给我路径对比和回放，不足 2 条时说明原因。
```

[专家规划](docs/grasp.md)可选左臂或右臂独立操作，另一臂保持。比如“在验收后的实验台上用右臂拿起蓝色气动接头，抬离支撑面后稳住。用 cuRobo，三路 RGB，输出 Detailed 和 Compact 两种 Think，验证 SuperManip 的训练加载。”要换任务，可以把上面的操作要求换成下列任一句。能否执行取决于物体几何、可达性和实际接触。

| 操作 | 给 Codex 的指令 |
| --- | --- |
| 抓起并保持 | 从上方抓住蓝色马克杯的把手，提起并稳定保持，到这里结束。 |
| 放进容器 | 从水果碗取出梨，夹住梨身较宽的部位，放入空碗后回位。 |
| 放到台面 | 把可乐瓶放到机器人 Base 坐标系下的桌面位置，目标 XY 为 (0.380, 0.406) 米。 |

**用独立 GPT 根据观测逐步操作**

```text
使用刚验收的苹果换碗场景目录，请让独立 GPT 根据三路 RGB、双臂状态和历史反馈
逐步完成苹果换碗。不要提供真值深度、物体位姿或相机标定。
请先说明需要的隔离授权，获准后再执行。保留每步观测、动作、反馈和独立重放结果。
不要切换到 cuRobo。
```

[独立 GPT 操作](docs/motion.md)目前限已接入的苹果换碗任务。更换布局后若需要轨迹，请明确要求对每个新场景重新规划。

### 导出训练数据

提供一条已经通过实测和独立重放的轨迹，指定交付到 `dataset`。专家轨迹会先独立预测操作意图，再对照当步专家动作标注。GPT 自主轨迹沿用执行前已记录的说明。涉及独立标注或审阅时，Codex 会先确认授权。

```text
请复验〈候选轨迹目录〉里的实测和独立重放结果，用这次实测补齐同步三路图像。
导出 SuperManip SFT 数据，保留详细和简短两版 Think，再配一份 Fast。
标注不得引用未来帧或编造视觉依据。完成独立审阅、整轨验收和训练格式检查后，
给我训练文件路径、通过的样本数和拒收原因。
```

[导出选项](docs/labels.md)可以直接用中文指定。默认只导出详细 Think。上例选择 `both` 和 `paired`，每条通过验收的轨迹得到两份 Think 对话和一份 Fast 对话，共用图像。

- **说明长度**可选详细 `detailed`、简短 `compact` 或两版 `both`。
- **监督内容**可选带说明的动作 `think`、纯动作 `fast` 或两者配对 `paired`。Fast 只改变监督内容，机械臂执行速度不变。

正式训练集按[任务和版本](docs/labels.md#正式训练集命名)存放。可直接说“把通用抓取数据发布到 `General_Pick` 的下一个版本”，或明确指定发布名。`General_Pick` 与 `General_Pick_And_Place` 各自从 `v1` 开始。同批轨迹后补的 Think 与 Fast 共用版本和图像。

### 继续上次任务

提供上次返回的完整目录。场景目录应含 `release.json`，候选轨迹目录应同时含 `run/` 和 `replay/`。只有 USD 文件或回放视频时，Codex 无法复验完整记录。

```text
检查〈上次任务目录〉的当前状态和验收记录，告诉我已经完成了什么、哪一步未通过。
如果只差视觉审阅，请检查原图并给出判断。如果需要重跑，先说明原因和修复建议，
保留原目录，暂时不要重跑。
```

### 用本地模型客户端标注已验收的专家轨迹

> 只对清单里的 10 条已验收 cuRobo 轨迹生成 Compact 和 Detailed 两版说明。在 Mac 上用 TokenLink 调用 GPT，推理强度 low，最多 8 并发，最多 300 次请求。使用独立测试队列，保留原结果，完成后分别报告两版整轨通过率。

[推理客户端指南](docs/inference.md) 说明如何准备独立队列、使用本地凭证文件、Mac 钥匙串或单次输入、切换兼容的视觉模型或 Codex、核对回执、统计开销并接入模拟器 Teacher。默认不访问外部模型。在线标注和在线闭环操作需要分别授权。

## 命令行快速开始

以下命令只读取环境和工单，无需启动 GPU 任务。先按[环境说明](docs/installation.md)准备共享资源。

```bash
./r2s.sh agent doctor
./r2s.sh agent tools
./r2s.sh agent route adapt trajectory --planner curobo
./r2s.sh agent plan examples/trajectory.json
```

| 需要的结果 | 入口 | 交付标准 |
| --- | --- | --- |
| 视觉资产 visual | [视觉设计](docs/visual.md) | Blender 工程、Cycles 预览、Isaac Sim 三机实渲与审图记录 |
| 仿真场景 scene | [创建](examples/studio.json)或[改造](examples/sunroom.json) → [场景手册](docs/harness.md) | 静置、可达性探针、视觉签收与依赖复验 |
| 操作轨迹 trajectory | [专家抓放](docs/grasp.md)或[自主控制](docs/motion.md) | 真实接触、操作成功、独立物理重放 |
| 训练数据 dataset | [标注和发布](docs/labels.md) | 同步 RGB、实测状态、独立验收、模板与监督掩码复验 |

### 从已有客厅生成两条抓放轨迹

空闲 GPU 编号按现场选择。执行前确认两张卡可用，第一张用于物理执行，第二张用于渲染。使用独立的新目录，保留失败与拒收证据。在本会话的 tmux 窗口执行并监控。

```bash
mkdir -p exp_output
job=$(mktemp -d "$PWD/exp_output/request-XXXXXXXX")
./r2s.sh agent build examples/trajectory.json --gpus 0 1 --output "$job/order"
./r2s.sh agent status "$job/order"
./r2s.sh agent verify "$job/order"
```

示例使用 `library:pick100_S011` 中 `feed` 的第 0 个右臂抓姿。改用自己的场景时填写签收目录的绝对路径，按实际物体更新操作参数。只有同一物体版本和对应手臂才能复用 `stored_grasp`。多条轨迹需指定 `count` 和足量候选，见[多样性检查](docs/diversity.md)。单独的 trajectory 不会自动发布训练样本。

## 范围与入口

默认使用 RoboDojo 原生 ARX X5 双臂、锁定的独立支架、头部和双腕同步 RGB。通用专家工单支持选一侧手臂抓取、放入容器和放至台面，另一臂保持。左右臂独立 Pick 已实测，双臂协作不在此接口内。独立 GPT 操作限已接入的苹果换碗任务。模型决策只用可观察信息。新任务需补充相应的操作与验收适配器。

- [架构](docs/architecture.md) · [输入边界](docs/inputs.md) · [机器人标定](docs/x5.md) · [控制协议](docs/protocol.md)
- [支撑面](docs/supports.md) · [布局增广](docs/variants.md) · [原生 USD](docs/simready.md)
- [Pick 基准几何质检](docs/geometry.md) 提供只读的 `diagnose geometry` 和 `diagnose geometry-report`，检查冻结库中的物体、夹指和支撑面，导出可离线筛选的报告。需要验证修复时，可为符合条件的单盒或单圆柱代理自动拟合分层、分件、带孔或不规则的复合碰撞体。使用独立 USD 层及相同 cuRobo 动作，比较 PhysX 抓取、逐步接触偏差及三机画面，保留源资产。还可在已修订的资产上用 `diagnose geometry-grasps` 筛选新抓姿，用 `geometry-replan` 重新求解 cuRobo 路径，独立重放后用 `geometry-replan-compare` 查看两条轨迹。
- `agent` 负责路由和工单，`motion` 负责执行与重放，`labels` 负责标注和数据发布。`library` 管理资产，`diagnose` 用于专项探针。`recipe` 限[桌装配方](docs/recipes.md)和对应查看器，须显式选择桌装复现。
- 开发者见 [ROADMAP.md](ROADMAP.md)。未实现的规划不参与 Agent 路由。
