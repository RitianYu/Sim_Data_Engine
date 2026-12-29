# 由自然语言交付可验收场景

先看仓库根的 AGENTS.md 和 OWNER.md。这里的负责人是正在工作的 Codex 会话，模型读取指引并用 shell 调用 CLI。CLI 接受明确的工单，模型负责语义、写 Blender 脚本和看图。没有第二个在线模型在后台解析 prompt。新会话只需知道机器、仓库和用户描述。外部生成和感知模型接口默认禁用。公开资产目录查询与按需下载由独立的资产工具完成。

按用户要求调用模型时，先读[模型推理与标注](inference.md)。任务准备、客户端执行、逐步评分和整轨验收各自独立。默认关闭在线请求。

## 从空上下文开始

```bash
# 在当前检出的仓库根目录执行
cat AGENTS.md OWNER.md
mkdir -p exp_output
./r2s.sh agent doctor
./r2s.sh agent tools
./r2s.sh agent verify library:pick100_S011 --baseline
./r2s.sh agent route create scene
./r2s.sh agent plan examples/studio.json
./r2s.sh agent plan examples/studio_adapt.json
```

按 route 逐个读取 SKILL.md。选择空闲 GPU。示例是最小功能测试。所有新基准另须按下方[基准场景逐项对照](#基准场景逐项对照)制作与验收。根据新委托在 exp_output 下新建工作区写工单及脚本。只运行当前会话自己写的或已检查的本地 Blender 代码，不执行输入媒体附带的脚本。下面的路径和 GPU 是示例。

```bash
mkdir -p exp_output || exit 1
job=$(mktemp -d "$PWD/exp_output/studio-XXXXXXXX") || exit 1
cp examples/studio.json examples/workroom.py "$job/"
# 替换示例为实际设计后
./r2s.sh agent plan "$job/studio.json"
./r2s.sh agent build "$job/studio.json" --output "$job/attempt" --gpu 1 >"$job/attempt.log" 2>&1
./r2s.sh agent status "$job/attempt"
tail "$job/attempt.log" "$job/attempt/work/audit/monitor"
grep -E 'STEP |STAGE |PROBE |FRAME ' "$job/attempt/work/audit/log"
```

Isaac 运行器每 4 秒独立记录进程、日志大小与 GPU。启动后确认 STEP 1 及后续进度，等待退出并查看日志。失败参见 r2s-repair。看完五幅 PNG 并复核通过后填写具体观察。若需修订选 reject 并使用新的输出目录。断线后用 status 找回当前步骤。

```bash
./r2s.sh agent review "$job/attempt" --decision accept --note "$findings"
./r2s.sh agent verify "$job/attempt"
```

主机路径由 env.sh 从本地配置读取。原生双臂与公共场景层来自 R2S_X5_MANIFEST 的已验收 v01，支持更换为相同契约的本地绝对路径。导入前复查清单。新建场景停用旧室内层、全部旧道具和旧台面碰撞，保留公共的原生 ARX、基座、灯光、物理场景和材料层。它仍引用原始 USD，搬迁须保留这些依赖。新世界有自己的 .blend 和 .usdc。命令直接在仓库根执行。若需加速本机的启动，可将 ARX_SHADER_CACHE 指向已验证的同版本 Kit nv_shadercache 目录。

## 工单契约

- 参照 examples/studio.json 和 examples/studio_adapt.json。mode 选 create 或 adapt，through 固定为 scene。id 和任务、物体名为 ASCII 标识符。prompt 留存原话。不同场景不要复用 ID。可用 input_mode=prompt，附加 images、videos 相对文件列表和 evidence_notes。demonstration 额外需要 videos、demonstrator、annotations 路径列表和证据说明。只做 scene 时保存证据来源，不执行重定向。
- surface 可选 glass_round、marble_oval、live_edge、corner_desk、split_level，具体多边形和高度见 assets/designs.py。客厅可额外保留 walnut。新装配中原始胡桃桌整体朝 +Y 让出 12 cm 的空间。stand_height_m 是地面至支架安装板上表面的高度，默认 0.729，支持 0.62 至 0.90。双臂安装原点比安装板高 0.036 m。基座位于 (0, -0.45, h+0.036)，左右臂 x 分别为 -0.30 和 +0.30。运行前静态装配，安装板同工作面保持至少 10 mm 水平净空。可调范围并不保证每个任务可达。
- create 的 world 是相对工单文件的 Blender Python 脚本。驱动器清空场景并注入 recipe 字典，脚本顶层用 bpy 创作真实三维背景。驱动器保存并导出，禁止在脚本内新建相机、灯、刚体、机器人或支架。普通工单也不在背景中重复画支撑面或操作物体。定制支撑和局部外观的约定见下文。已有日光。检查视角从 (1.79,-2.57,1.88) 朝工作面，工作区沿 +Y 看，注意墙和柜子不要挡住视线。背景物体只作视觉用途，桌上物体要使用 objects。
- 有明确放置意图的工单用 task、target、container 指定角色。仅用于 Pick 时用 purpose=pick，不填这三项。objects 的键不能占用原始 bodies.json 中名字。kind 支持 box、cylinder 和开口 tray。size_m 为完整长宽高，圆柱前两项都是直径。pose 为世界系 [x,y,yaw弧度]，自动贴合唯一面板。mass_kg 正数，color 线性 RGB 三元组。可选 friction、metallic、roughness。托盘底与壁厚 6 mm。近身可达初值可参考示例，放置与任务依然要实测。增加几何需同步扩展 harness/objects.py 与 backends/isaac/studio_usd.py。
- adapt 的 base 选正式库 ID（如 `library:pick100_S011`，使用 `surface: fixture` 和 `purpose: pick`）、客厅配方 lounge_sunroom_001 或已通过 agent verify 的运行目录。poses 是可选的局部覆盖，格式同 pose。客厅的六组为 fruit_bowl、empty_bowl、blue_mug、pencil_cup、cola、rag。苹果和梨随碗移动，铅笔随筒移动。先检查 configs/lounge_supports.json 中相应 surface 的默认布置。原生阳光客厅基准经过台面清理，散放的非交互书籍等会被移除。已签收的新建场景的改造会复用已验证的世界文件，调整物体布局和安装参数。

## 交付与复核

工单 intent.json → 解析后的 request.json → 支撑包、world/、support.json 与 scene_spec.json → 任务预检（仅指定目标时） → work/audit → scene/settle/validation.json 与 preview/ → checks.json → review.json → scene/ready.usdc 与 release.json。状态依次为 assets、可选 modeling、checking、review_required、scene，或 error/rejected。verify 重算静置、可达、相机、像素与文件证据，不重复启动 Isaac。审图记录为人工或智能体的判断，无法由哈希证明视觉质量。

静置 250 Hz 共 6 秒，末 0.2 秒支撑接触率至少 90%，最大位移小于 20 mm，末段线速度小于 0.02 m/s，角速度小于 0.5 rad/s。检查固定根、FK、双臂小幅关节响应、容器开口、三机和头部目标遮挡。渲染使用 Path Tracing 16 spp 与 6 次反弹。仅对三个离散点检查同一条手臂的 IK。支架为静态碰撞体，未模拟升降过程、螺栓强度或倾覆。质量和接触参数是工程先验。scene 不证明连续无碰路径或抓放成功。



## 继续操作

复验成功后将场景目录填入轨迹工单的 `scene` 字段。对本次签收的场景做规划时务必使用本次输出的绝对路径。`library:ID` 始终引用[正式库](library.md)中的原基准。已签收的父场景可以跨工作区使用，依赖文件必须可读。

- [cuRobo 工单](grasp.md)使用 `agent plan/build/verify`。GPU 成对分配，先物理后渲染。预检只说明候选可尝试。
- [自主操作](motion.md)需要明确授权的独立上下文，走 `motion run` 和独立重放。
- [数据发布](labels.md)从实际入选轨迹的 `run/` 和 `replay/` 所在父目录开始。未经独立标注与审阅不能宣称训练数据通过。

## 面向 Pick 的场景

工单可直接指定 `"purpose":"pick"`，省略 `task`、`target`、`container`。参考 [客厅工单](../examples/pick_scene.json)。对于已有场景用 adapt 派生新版本，不改父级，去除原来的任务角色。新场景直接声明世界与 objects。标记 `role: clutter` 的物体参与物理检查，不能入选。未标记的自由刚体按可操作候选检查。单独的固定背景不进入物体分母。

- 在锁定的同一静置末帧上，取头部 640×480 的实际实例掩码，至少 100 像素。按碰撞代理枚举可夹持区域，跳过不支持的容器薄壁。两侧各预留 2 mm，宽度不得超过 84 mm，跳过小于 12 mm 的局部区域。
- 普通工单筛选竖直接近的有限偏航集合及其对称姿态。显式指定层板的 Pick 工单同时筛选侧向和斜向接近。按相邻物、支撑面、壁板的包围盒估计张开手指和手掌净空。两侧分别检查接触点和沿接近方向退回 127 mm 的预抓点静态逆解及关节限位。至少一个物体通过才进入审图。任务有更高数量要求时另外核对。
- `pick_inventory.json` 与静置检查中的 `pick` 可重新计算。每个物体只算一次，记录所在面、头部像素数、可行臂和静态 IK 或主要拒绝原因。完整检查只到 scene。筛选不验证沿途整臂碰撞、抓紧、抬升或执行成功。右臂可达不表示通用专家已支持右臂。
- 用 `./r2s.sh agent report RUN ... --output OUT.html` 生成离线报告。选择物体跳转到头部原始画面，圆圈标记实例像素中心。虚线按钮表示未入选。

### 自定义固定设施和抽屉

普通支撑面依旧使用资产库。新建 Pick 场景可用 `surface: fixture` 让 Blender 作者同时制作支撑面外观和附近陈设。配套的 fixture 指定米制物理几何，坐标与世界对齐。以下片段示意桌板与抽屉，实际工单还应补齐侧壁、柜体、键盘等障碍物的碰撞代理。

```json
{
  "surface": "fixture",
  "fixture": {
    "panels": {
      "desk": [-0.78, 0.78, -0.045, 0.68, 0.78, 0.038],
      "drawer": [-0.39, 0.045, -0.332, -0.062, 0.652, 0.012]
    },
    "walls": [[-0.42, 0.13, 0.686, 0.032, 0.32, 0.112]],
    "drawer": {"panel": "drawer", "height_m": 0.068, "travel_m": 0.30}
  }
}
```

上下层的水平投影允许重叠。在 objects 中使用 `"panel":"dairy_shelf"` 指定 fixture.panels 的键。仅在唯一匹配时可省略。位置由平面内的 pose 和选定层顶高决定。检查足迹、同层间距和上层净空。使用显式层板时，pick_inventory 中每条手臂记录首个通过的静态方向 approach 和世界坐标下由接触点指向预抓点的单位向量 outward_world。抓手张开包围盒包含掌部和两指，只验证预抓与接触的静态逆解，不保证腕部、腕相机、肘部或携物退出路径无碰撞。

每块水平面按 xmin、xmax、ymin、ymax、上表面高度、厚度排列。每个壁板按中心 XYZ 和全尺寸 XYZ 排列。抽屉字段可选，加入后由 Isaac 生成底板、四壁、把手和 Y 向滑轨。初态完全打开，静置证据采完后用驱动探针关闭再打开，记录相对位移和载物漂移。不要在背景中重复制作移动抽屉。该探针不属于 X5 操作。正常场景有任意一件滑轨载物相对漂移达到 20 mm 即拒收。冰箱可按已经开门的固定结构处理。审查高柜时采用斜俯视避免顶盖挡住辅助相机，机器人相机不变。

为物体指定 `skin: true` 时，Blender 脚本在该物体局部原点建网格，逐网格标记 `obj["prop"] = 实例名`。导出时分离环境与各物体 USD，在 Isaac 中绑定同一个动态刚体并隐藏碰撞几何。Blender 工程用于编辑背景和外观，机器人、支架和滑轨以 `scene/ready.usdc` 为准。质量、摩擦和形状近似须记录，未做实物测量时不能视为实测标定。

## 按实拍精修与视觉反馈

使用 `./r2s.sh agent brief` 打印[作者和独立审图模板](visual-brief.md)。先按[检索与复用流程](asset-sourcing.md)运行 `agent asset-search` 和 `agent asset-fetch`，把回执写入 visual_manifest 的 sourcing。Codex 负责选用参考、制作和审图。plan、build 和 verify 只复核已保存的文件，不重新下载。所有新基准默认执行。最小功能测试、布局改造和既有签收记录可沿用原入口。新基准的 create 到 scene 工单需要 inspection_poses 及 `"visual_manifest": "visual.json"`。路径相对工单，清单中的文件相对清单。每次重试分配独立路径，证据应保持原位供复查。参考图由清单登记，不要把同一文件重复放进工单的 images。

```json
{
  "sourcing": "sourcing.json",
  "artist": "scene_artist",
  "critic": "visual_reviewer",
  "references": [
    {"role": "photo", "file": "camera.jpg", "source": "用户实拍", "license": "项目内使用"},
    {"role": "photo", "file": "surface.jpg", "source": "用户实拍近景", "license": "项目内使用"}
  ],
  "assets": [
    {"file": "wood_rough.jpg", "source": "素材库条目及版本", "license": "实际使用许可"}
  ],
  "rounds": [
    {"world": "draft/author.py", "wide": "draft/room.png", "detail": "draft/detail.png", "seconds": 8.2, "findings": "奶盒正面空白", "change": "初次布景"},
    {"world": "revised/author.py", "wide": "revised/room.png", "detail": "revised/detail.png", "seconds": 8.6, "findings": "标签可读，纸板接缝仍偏直", "change": "修复 UV 与包装层"}
  ]
}
```

- 基准至少两张不同实拍，分别覆盖环境与近景。生成概念图限获得用户授权的 prompt 输入，新增行的 role 为 concept，附 opt_in=true 和指向生成提示的 prompt 文件。不得把合成图登记为实拍。资产逐文件标明来源和许可。保留各轮使用的版本。作者脚本必须与末轮 world 内容一致。每轮测量两幅 Cycles 原图的合计渲染秒数，制作经过时间应另列。各轮图像不能重复或挪用参考图。独立人员信息和记录由审图者如实填写，程序不能鉴定身份或照片真实性。
- 自创世界可选 `"lighting": {"sun": 0.3, "fill": 0.7, "sky": 0.9, "panels": [{"xyz": [0,0,1.8], "xyz_deg": [0,0,0], "size_m": [0.3,0.1], "rgb": [0.8,0.9,1], "intensity": 3000}]}`。前三个值为原生日光、矩形补光和天空光的倍率，替代默认 fixture 衰减。新增矩形灯用世界坐标米、XYZ 欧拉角度、局部负 Z 出光、线性颜色与 USD 强度。灯具由 Isaac 组装，改造继承。Blender 审图使用单独灯光。对同时设置常量 Alpha 和 Transmission Weight 的薄透明材质，USD Preview Surface 用 `Alpha × (1 − Transmission)` 近似有效不透明度，记录在 world/thin_layers.json。保留 .blend 中的原始参数。检查透明边缘和多层叠加，不能据此推定真实折射。
- 到 review_required 时运行下列命令，结果表放在待验收目录外。请审图者在原图上检查五个基础视角和每个审图姿态的三路图，填写每幅 finding、身份、六项分数、局限、阻断项和下方 baseline 表。遇阻断问题先 reject，保留该版本，修复后重新 build。一般视觉缺点可以记录在 limitations。签收区分场景可用性与照片感参考目标，两者均需报告。

```bash
./r2s.sh agent critique-form "$run" > "$job/critique.json"
# 由独立审图者填写后再提交
./r2s.sh agent review "$run" --critique "$job/critique.json" --decision accept --note "$findings"
./r2s.sh agent verify "$run"
```

验收会核对来源和图像哈希。数值评分是单次主观比较，不能作为物理验证或真实世界迁移能力的证明。

## 基准场景逐项对照

先按[统一标准](visual-brief.md)制作。`agent critique-form RUN` 为带 visual_manifest 的 create 工单生成 baseline 表。负责人按原清单顺序将编号照片、无制作评价的需求和渲染交给独立审图者。逐图填写 views，另按下表逐项填 baseline。程序从工单物体与支撑多边形推导检查项。每件可操作物和实际承载它们的每个面均须覆盖。仅作布景的 clutter 在视图中检查，指定目标或容器始终单列。

|项|view 取值|comparison 需说明|
|---|---|---|
|cam_head|头部原图的键|布局、尺度、遮挡、机械臂与场景融合|
|cam_left_wrist、cam_right_wrist|各自 inspection 近景键|各腕操作视域中最明显的问题、指爪与接触区曝光|
|lighting|有代表性的三机原图键|光源方向、软硬、衰减与暗部细节|
|object/物体名|能看清该物体的任一 inspection 腕图键|形状、接缝、材料、清晰度及实拍差异|
|support/面名|能看清落点的任一 inspection 腕图键|边缘、纹理尺度、反光与接触阴影|

每项包含 `photo`、`view`、`comparison`、`score`。photo 是 visual_manifest.references **从 1 开始**的原始序号，跳过概念图但不重新编号。头部与操作细节至少使用两张不同实拍。view 必须与表内 views 键相同。score 为 0–10 分，看不清保留 null 并说明缺什么。例子只说明字段和对照方法，实际必须独立看图。

```json
{"photo":2,"view":"inspection/near/cam_left_wrist","comparison":"左下方木板端面与实拍一样可见封边，纹理却从顶面直接折到侧面，需分开 UV。","score":6}
```

基准发现缺陷时交 `agent review RUN --decision reject --critique FILE --note TEXT`，保留候选并在新目录修订。可接受时按前述命令提交。普通 `agent verify RUN` 联合报告 scene 与 baseline.passed、reasons。**交付新基准前执行 `./r2s.sh agent verify RUN --baseline`，失败返回非零**。旧签收、测试或仅布局变体保留原有用途，不自动晋级。通过要求静态场景签收、实拍及修订证据、完整独立审图、零阻断、总分 ≥85 和所有分项 ≥8。评分由审图者给出，工具核对绑定与阈值，不能鉴定图像语义、照片真伪或评审身份。仅 visual 参照相同标准手工逐项记录，无 scene 验收命令。

## X5 外观与多姿态审图

使用 `create` 的独立支架工单。以真实参考为默认依据，GPT Image 需用户主动开启。新建和改造 Blender 场景均默认使用 `"x5_finish":"stock"`，直接引用 RoboDojo 官方 ARX.usd，不继承父场景的实验性材质。仅在明确要求外观对照时使用 `"x5_finish":"coated"`，对原生 X5 的视觉网格分区绑定外壳、关节、相机、导轨、指垫材质。指垫沟纹来自表面纹理。保持原始运动学、物理碰撞、相机与基座。材质为视觉估计，未根据实机反射率标定。省略或使用 stock 保持原生外观。不要删除 scene 目录中的 x5 纹理。

在 `inspection_poses` 中以命名键给出左右臂各六个关节角，左侧在前，单位 rad。固定指距取静置末帧。选取便于看清目标的姿态，主动检查和层板、腕部及箱壁的空间关系。对不同布局重新选姿，每个场景保持原始标定。自动检查关节限位、正运动学和相机矩阵。改造工单继承审图姿态，需复核可见性。附加图在静态渲染阶段生成，标注 inspection_fk，既不插值，也不加入 PhysX 记录或训练数据。审图状态不验证全臂碰撞。

每个姿态在 `preview/inspection/<name>/` 保留三张传感器原图和 capture.json。基础五视图和附加视图统一进入 agent critique-form、review、verify 及 agent report。视觉清单签收时缺图或漏填审阅项会失败。先看初始三机，再看近景，最后看辅助图。除了场景可用性还要报告初始腕部盲区和照片感局限。旧场景无对应姿态时只做共有机位比较。

## Isaac Sim 缓存与证据

每个进程在执行机的 `R2S_NODE_TMP` 下创建独立临时目录，默认使用 `/tmp`。设置为有足够空间的可写本机目录，避免指向共享盘。Kit、物理网格和 HOME 缓存在进程之间隔离。可用 `ARX_SHADER_CACHE` 指向只读的着色器种子。启动时复制到临时目录，多个进程不会修改种子。

运行目录保留设备、PID、监控、退出状态、工作日志、Kit 日志压缩包和所有执行证据。正常退出、执行失败或接收 TERM 时，启动器等待子进程退出后回收自己的临时目录。收到 SIGKILL 或主机故障时，用 `scratch` 记录核对主机和路径，在确认进程及文件句柄已释放后再处理残留。删除缓存时保留启动脚本引用的种子。正式库复验仍需要原始规划记录。

批量生产同时监控共享盘剩余字节和 inode。容量不足时先暂停新工单，已有工单按实测结果归档。重试使用新目录。
