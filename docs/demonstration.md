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

## 同步交付

在 `$JOB/take` 由作者保存以下四份成品。

| 文件 | 检查方法 |
| --- | --- |
| scene.blend | 保留可编辑几何与动画，打包贴图。在独立 Blender 进程重新打开并检验各帧。CLI 只核对容器标记及内容摘要 |
| replica.mp4 | 纯渲染，无原片合成，宽高比和帧数匹配原片。逐帧相对 PTS 误差不超过 1 毫秒。变帧率视频应按原时间轴编码 |
| novel.jpg | 用工程重新渲染的新机位。保留原片看不到的区域的推断说明 |
| tracks.json | 包含 video_sha256、method、limitations、labels、events 和 frames。labels 映射点名到中文名。frames 从 0 连续排列，每帧有 frame 和 points。每个点都有场景米制 xyz、原片像素系投影 uv 和可见观测 observed，缺失观测填 null |

可选 `probes.json` 用于给独立接触试验关联证据。每项为 track、frames 首尾闭区间、record 与 replay 两份独立 NPZ 相对路径、pairs 接触键列表和 scope 简介。NPZ 包含 frame、motion（世界 XYZ 与 XYZW）、command、drivers 和逐步接触计数。检查两次输入和接触记录、姿态重放以及对应物体位置。局部测试不得替代整机实测。

```bash
./r2s.sh agent demo-fit "$JOB/source" "$JOB/take" --title "工具台" --output "$JOB/fit"
./r2s.sh agent verify "$JOB/fit"
./r2s.sh agent demo-report "$JOB/fit" --output "$JOB/site" --with-projects
```

可在 demo-report 后接多个 fit 目录。浏览器打开 `site/index.html`，支持切换场景、暂停逐帧、调速、滑动对比、显示轨迹和下载。原片与渲染共用一条视频流，原片侧会重新编码，音频不进入网页。网页包含私有原片画面，请限定访问范围。仅在要携带工程时启用 `--with-projects`。

**验收边界**　点击事件检查接触与放开、操作顺序、失败尝试和末态。拟合残差不代表独立留出验证或毫米级三维精度。视频拟合永远保持 task_verified=false、sft_eligible=false。正式 X5 工单仍需通过原有的工位、标定、操作适配、实测、独立重放和三机验证。缺少适配器时不能自动改用无示范约束的专家动作。
