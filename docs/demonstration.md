# RGB 示范与逐帧复刻

用户可以只交一段 RGB 视频。Codex 在本机或执行主机上做视觉分析，编写场景与动作拟合脚本。CLI 负责解码、生成参考资料、求解支持的运动链、核对结果和导出网页。没有后台模型自动替你制作一个房间。

## 从原片开始

给 Codex 的例子

> 根据这段双臂收纳工具的视频，复刻操作空间、手臂与物体的运动。保留第一次没拿稳的尝试和所有遮挡。用相同的机位和播放时钟比较，给我可编辑 Blender 工程、新视角和同步网页。

```bash
mkdir -p exp_output
JOB=$(mktemp -d "$PWD/exp_output/demo-XXXXXXXX") || exit 1
./r2s.sh agent route create visual --input-mode demonstration --reference photos
./r2s.sh agent demo /absolute/path/to/robot.mp4 --output "$JOB/source"
./r2s.sh agent verify "$JOB/source"
```

一个工单对应一条视频时钟。默认示范者为机器人。传入人手视频时加 `--demonstrator human`。可加 `--annotations FILE ...` 登记原始标注，也可加 `--artist`、`--prompt`、`--count 12`。多段独立任务各建一个工单。多个机位属于同一任务时，先核实同步、标定和尺度，从中选择主时钟。

- `demo.json` 记录源视频、标注、内容摘要、零基帧号、逐帧显示时间和粗略帧差。帧差受相机运动和字幕影响，不能作为抓取判定。
- `author/brief.md`、`contact.jpg` 和 `frames/` 传递实拍证据和视觉要求。首尾帧及分段选出的清晰动作帧只用于导航。作者仍需检查原片、快动作、接触前后与遮挡。
- 保留原片时间。加速视频中的水印和动作周期可用于推断仿真时间，必须记录依据。没有直接测量就不要声称恢复了原机器人执行时钟。

## 复刻场景和运动

遵守[视觉制作规范](visual-brief.md)。参考帧与标注作为证据，严禁把原片投影成背景、当贴图或拼入渲染。独立制作实体几何、材质、灯光和可动关节。保持机位，检查物体从遮挡中出现的时刻和另一个相机视角。记录尺度锚点、未观测环境、姿态分支歧义、拟合用点和局部物理证据。

**可选的三段连杆求解器**适用于肩、肘、腕、夹持中心可用三段近似的机器人。作者从原片拟合相机和几何，读取可见关键点并记录遮挡估计。用户无需提交这些数据。将以下结构的 `rig.json` 放在工作目录。

| 字段 | 约定 |
| --- | --- |
| video_sha256 | 原片的 SHA-256，与 demo.json 中对应文件一致 |
| camera | intrinsics 为 [fx,fy,cx,cy]，center_m 是世界系相机中心，world_to_camera 是 3×3 旋转矩阵。相机 X 向右、Y 向下、Z 向前 |
| arms | 以臂名为键，每臂含 label、lengths_m 三段米制长度、base_m 和 anchors。可选 min_z_m 为肘腕指最低高度，max_y_m 限制指端工作面 |
| anchors | 每个锚点的 frame 严格递增，包含首尾。pixels 按肘、腕、指端的顺序给出 6 个原图像素值。tip_z_m、sigma_z_m 提供末端高度及标准差。visible 表示指端有可见观测。opening_m 为夹爪开口。可在每个锚点重设 base_m |
| initial_deg | 锚点的五个连续角度，依次为上臂和前臂的共用方位、上臂仰角、前臂仰角、末段方位和仰角。方位自 +Y 转向 +X，仰角朝 +Z |
| method、limitations、events | 方法说明、非空局限列表和按时间排序的事件列表。每项事件为 frame、label |

```bash
./r2s.sh agent demo-solve "$JOB/source" "$JOB/rig.json" --output "$JOB/arms"
```

输出 `arms/tracks.json` 记录逐帧位置、图像投影、可见观测、关节中心、视觉角度和开口。运动插值使用视频显示时间。这些角度属于近似运动链，不能直接驱动硬件。人手、不同机构、移动相机和复杂底盘由作者另建约束并输出相同轨迹结构。

**可选真机数据**只有在相机、时钟、TCP 定义和单位已确认时才加入拟合。向 rig 添加 registration，给出 annotation_index、world_from_base 刚体 4×4 矩阵、start_s 和 seconds_per_video_second。此时 arms 的键只能为 left 或 right。标注 NPZ 需含单调递增的 t 秒和形状 N×2×7 的 eef_base，左右臂顺序，XYZ 米和 WXYZ 单位四元数。把视频相对秒数乘时间比例并加起始偏移得到标注时间。当前只约束锚点的 TCP 位置。缺少 registration 时仅登记输入，时钟覆盖不足会拒绝执行。

## 冻结动画母场景

入口、独立评审和返工规则与[其他输入](harness.md#三种输入共用一套视觉验收)相同。这里以机器人示范为例。每个工单只处理一个原片时钟。制作前可在 `agent demo` 后附加 `--keyframes 50 177`，把关键接触和放开时刻加入自动抽样。数字从零计，不能越界。

作者从原片读出工作面尺度、相机投影与前中后景。按原机位拟合姿态并把估计写成逐帧 `tracks.json`。执行 `agent demo-solve` 只是可选的辅助。使用米制、贴图打包的独立工程。第 i 帧对应 Blender 的 i+1 帧，活动相机复刻原片机位，允许自身运动，禁止标记切机。另建名为 `novel_wide` 和 `novel_detail` 的独立相机，检查广角和操作细节。

每个版本提供 scene.blend、author.py 和 design.json。design 记录 place_light、must_have、inferred 和 revision。must_have 与 inferred 是非空字符串数组。materials 为来源清单，每项含 source、license，可带 file。exposure_gain 是覆盖全片的线性增益（0.125 至 8），在草稿阶段校准。可指定从零计的 novel_frame。可用 author_files 列出脚本同目录依赖的 JSON、Python、CSV 和 NPZ 文件名，工单会复制并校验。遇到已降噪源片时可设 sensor_exposures（1 至 8，默认 1）。此参数仅对同一时刻、同一线性画面多次独立运行 VTT 传感器噪声模拟并求均值。全片使用相同配置，不混合相邻帧。请保留所有脚本依赖、材质来源、动作估计和每次改动的证据。

```bash
# d0 和 d1 是作者在看过原图后制作的草稿和修订版
./r2s.sh agent render "$JOB/source" "$JOB/d0/scene.blend" \
  --author "$JOB/d0/author.py" --design "$JOB/d0/design.json" \
  --draft --gpu 0 --output "$JOB/draft"
# 对照 draft/review.html 后修改几何、材质、灯光和动画
./r2s.sh agent render "$JOB/source" "$JOB/d1/scene.blend" \
  --author "$JOB/d1/author.py" --design "$JOB/d1/design.json" \
  --previous "$JOB/draft" --gpu 0 --output "$JOB/master"
./r2s.sh agent critique-form "$JOB/master" > "$JOB/master-review.json"
```

传入的是包含 demo.json 的完整目录。示范保留原片本体。需要派生 X5 工位时，先单独制作并签收去掉原片机器人的静态环境，再接入原工位装配和重定向流程。传入其中的 author 目录只会得到普通实拍参考，无法进入源视频交付。母场景按 2160 像素宽渲染，Cycles 自适应采样上限 288，最多 16 次反弹。VTT 相机标定模式保持像素几何。每张原图、同刻渲染和两个新机位都要看。请由独立审图者填写表单。按实际结论执行以下一条。

```bash
# 拒收后在新目录修订。下轮 --previous 可引用退回记录，继续精修时也可引用已复验的母场景
./r2s.sh agent review "$JOB/master" --decision reject --note "按记录修订" --critique "$JOB/master-review.json"
# 仅在每项已独立通过时执行 accept
./r2s.sh agent review "$JOB/master" --decision accept --note "已检查全部视角及必需项" --critique "$JOB/master-review.json"
./r2s.sh agent verify "$JOB/master"
```

## 复核成片并交付同步对比

```bash
./r2s.sh agent demo-render "$JOB/source" "$JOB/master" \
  --tracks "$JOB/d1/tracks.json" --gpus 0 --output "$JOB/take"
./r2s.sh agent demo-fit "$JOB/source" "$JOB/take" --master "$JOB/master" \
  --title "工具台" --output "$JOB/fit"
./r2s.sh agent demo-report "$JOB/fit" --preview --output "$JOB/inspection"
./r2s.sh agent critique-form "$JOB/fit" > "$JOB/replay-review.json"
# 独立审阅 inspection/index.html、fit/source/ 和 fit/render/ 的定帧，填写成片审查表
./r2s.sh agent review "$JOB/fit" --decision accept --note "复核原片事件与母场景画质" \
  --critique "$JOB/replay-review.json"
./r2s.sh agent verify "$JOB/fit"
./r2s.sh agent demo-report "$JOB/fit" --output "$JOB/site" --with-projects
```

- 正式渲染复用已验收的工程、采样设置、VTT 相机和曝光。视频采用原片尺寸（宽高需为偶数），输入多张卡时按帧分工。解码后核查全部时间戳，误差上限为 1 毫秒。成片复审在相同源帧比较高质量母图和编码后画面，并增加所有动作事件。查看接触连续性、遮挡、过曝、降噪细节、闪烁和末态。失败退回，用新目录返工。
- `demo-render --preview` 可在修订期间诊断未签收的非草稿工程。手工产物和旧版数据可使用不带 master 的 demo-fit，接着用显式 `demo-report --preview`。预览永远不构成视觉签收，不能直接转成正式交付。修改母场景、源片、轨迹、渲染、审查表或影像后要重新校验相应阶段。默认导出逐案复验，任一案例失败即阻断整包。
- 可选的 probes.json 关联局部接触试验。每项包含 track、帧范围 frames、独立 NPZ 路径 record 与 replay、接触键列表 pairs 和 scope。复核驱动输入、逐步接触和物体位姿。姿态已修改时不要沿用先前试验。
- demo-report 可接多个 fit 目录。打开 site/index.html，同步播放、切换、逐帧检查和查看新机位。原片和渲染同用一个视频时钟，原片侧会重编码，网页不含音频。网页含私有原片画面，限制访问范围。需要携带工程时才用 --with-projects。

**验收边界**　静帧和回放的独立签收都不能证明人类盲测、关节真值或实机可执行性。拟合残差受参与拟合的关键点影响。视觉复刻保持 task_verified=false、sft_eligible=false。正式 X5 工单仍需原有的工位、标定、操作适配、实测、独立重放和三机验收。

正式导出时可加 `--with-review`，在本地网页中展开母场景与成片的七项观察、检查数量与局限。默认不分发评语。包含实拍、评语或工程的包仅留在授权范围内，分发前核对内容。`--preview` 和 `--with-review` 互斥。
