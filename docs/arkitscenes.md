# 从真实三维重建数据制作可编辑房间

**最低输入为两张重叠的 RGB 照片，每张附内参和位姿。** 有深度的机位可额外测量几何误差。ARKitScenes 有原生整理工具，其他数据集按下文转换为 JSON。无需下载整个数据集或重建网格。

每次选一间完整的功能房。Agent 从空白 Blender 工程开始，逐房建模、选材、布光、比对和改进。CLI 负责整理输入、复现相机、测量、渲染以及派生机器人工单。它不会调用云端模型，也不会自动制作未知几何。禁止把数据集的网格、点云拼面、深度转网格、照片投影、背景板或实拍纹理用于成品。外部高质量 PBR 要有许可和来源。

## 通用入口

按[安装手册](installation.md)配置 `SIM_PY` 后，从仓库根目录开始。导入、制作资料和稀疏测量只需主环境。每个输出都使用新的路径。

```bash
source env.sh
mkdir -p exp_output
RUN=$(mktemp -d "$PWD/exp_output/rooms-XXXXXXXX")
./r2s.sh scan ingest "$MANIFEST" "$RUN/capture"
# 准备 posed.json，capture 字段指向同目录的 capture
./r2s.sh agent brief --request "$RUN/posed.json" --output "$RUN/author"
```

MANIFEST 指向 JSON，见[两张图的最小样例](../examples/rooms/views.json)。示例为 1280 × 960 平行相机，向右平移 0.30 m。使用时替换成自己的标定和图片，图片路径相对于清单，必须在同一目录树内。示例不含照片。

| 字段 | 约定 |
| --- | --- |
| `frames[].rgb` | 去畸变 PNG 或 JPEG。使用实际存储的像素方向。裁剪、旋转或缩放时同步更新标定。 |
| `frames[].intrinsics` | 原图像素单位的 `[fx, fy, cx, cy]` 或零斜切的 3 × 3 K 矩阵。左上为原点。 |
| 位姿三选一 | `c2w_cv` 为 OpenCV 相机到世界，`w2c_cv` 为反向变换，`c2w_blender` 为 Blender 相机到世界。按行写 3 × 4 或 4 × 4 刚体矩阵，列向量相乘。OpenCV 相机朝 +Z、右 +X、下 +Y。Blender 相机朝 −Z、上 +Y。世界坐标约定 Z 向上。 |
| 可选 `pose_unit_m` | 清单顶层，每个平移单位相当于多少米，默认 1。若位姿仅有相对尺度，用已知基线或实测物距确定该系数。 |
| 可选 `frames[].depth` | 部分或所有机位均可提供。和 RGB 同分辨率、配准的 16 位 PNG，表示相机轴向 Z。使用深度时在顶层写明 `depth_unit_m`，毫米为 0.001。0 和 65535 表示无效。转换成毫米后保留 50 到 65535 之间的值，至少 10% 有效。 |
| 可选元信息 | 顶层 `dataset`、`visit_id`、`video_id` 和逐帧 `key` 用简短英文或数字标识。缺省键从 `view_0000` 开始。 |

两张输入都用于制作。三张起默认留出最后一张，也可用 `scan ingest ... --check-key KEY` 指定。只把 `author` 里的资料交给作者。若作者已见全部照片，使用 在请求中设置 `seen_all` 为 true，避免将已见视角计作独立验证。留出是一项工作约定，原始输入仍保留在本机。

### 没有深度时如何量尺寸

相机标定决定从哪里看，单个像素只给出一条射线。两张图能看清同一桌角时，可用[对应像素示例](../examples/rooms/landmarks.json)做稀疏三角测量。每个点在至少两个参考机位标出原图像素，不能用旋转后的缩略图坐标。

```bash
./r2s.sh scan measure "$RUN/capture" "$LANDMARKS" "$RUN/points.json"
```

输出包括米制坐标、最大视差角和逐视角重投影误差。示例点应在世界坐标 (0, 2, 1.4) m。视差角小于 1° 或交点落在相机后方时拒绝测量。低重投影误差仍可能来自重复花纹或错误匹配。纯旋转、未知尺度、遮挡和缺少纹理都会限制复刻精度。机械臂工作台、地面、支架及开口净空应优先用独立实测距离或有效深度复核。没有深度的帧只做光学标定检查和图像对照，不报告深度误差。

## ARKitScenes 原生入口

沿用上面的环境设置，为原生输入另建 RUN。以下命令中的 RAW 指向解包的官方 raw 根目录，含 metadata.csv 以及 Training 或 Validation 下的各视频目录。ARCHIVES 指向整理后的证据目录。仅有现成证据包时可从 select 开始，已有 selection.json 时可从 prepare 开始。现成包无需再次下载。所有输出均使用新路径。

```bash
source env.sh
mkdir -p exp_output
RUN=$(mktemp -d "$PWD/exp_output/rooms-XXXXXXXX")
./r2s.sh scan catalog "$RAW" "$ARCHIVES"
./r2s.sh scan select "$ARCHIVES/catalog.zip" "$RUN/pool" --count 3
SELECT="$RUN/pool/selection.json"
VIDEO=$("$SIM_PY" -c 'import sys,json; print(json.load(open(sys.argv[1]))["scenes"][0]["video_id"])' "$SELECT")
./r2s.sh scan pack "$RAW" "$ARCHIVES" --selection "$SELECT" --video "$VIDEO" --frames 20
./r2s.sh scan prepare "$SELECT" "$ARCHIVES" "$RUN/capture" --video "$VIDEO"
./r2s.sh scan stations "$RUN/capture" "$RUN/stations.json" --expand-with "$ARCHIVES"
# 准备 posed.json，capture 字段指向同目录的 capture
./r2s.sh agent brief --request "$RUN/posed.json" --output "$RUN/author"
```

catalog 根据元数据和家具框建立候选表。select 按 visit 去重和粗筛，候选仍需目检清晰度、房间边界、相机覆盖、可操作空间和多工位可能性。pack 仅封装轨迹、物体标注、配对帧和来源记录。每个视频使用独立的 VIDEO.zip。旧压缩包中的其他内容不会进入场景。

prepare 可追加 `--keys KEY1 KEY2 KEY3 ...` 限定同一房间的帧，至少保留三组有效输入。键为视频 ID 加下划线和时间戳，不带扩展名。追加 `--check-key KEY` 指定与建模分离的检查帧。若作者已查看该图，必须按已见参考机位披露。默认输出坐标以米为单位，XY 保留原值并扣除地面高度先验。只有显式传入 `--radius R --zone N` 才重新定位局部工作区。用 capture.json 的原点变换与 c2w_blender 还原相机，记录地面标注和实测偏差。

原生路径依赖配对的 wide、wide_intrinsics、highres_depth、lowres_wide.traj 和 3dod 标注。只有带位姿的 RGB 时，改用通用入口。capture.json 保存完整标定。work/points.npy 是稀疏深度采样，用于复核支撑面、空隙和空间关系。禁止将其连成表面。stations 提供候选工位，不能替代对椅子、吊柜、屏幕和机器人净空的检查。没有候选时应复核真实尺寸，明确哪些物体需移走，单独准备经过审查的原生工单。

## 按视角制作和复核

1. 阅读 `author/brief.md`，检查 `contact.jpg` 和 `authoring.json` 标明的原图、相机、房间框与可用深度。先看物体边界、墙面和地面，再记录工作面、几何遮挡和两处潜在工位。稀疏点只用于测量。检查房间的光源、墙角接缝、木纹方向、金属高光、玻璃厚度、织物褶皱和接触阴影。近景与头部视角看到的背景都要建模。
2. 填写 `author/design.json` 中的光照描述 `place_light`、逐机位物件列表 `objects`、非空必备清单 `must_have`、材质来源 `materials` 及推断区域 `inferred`。逐项注明可检查的视图。用可复跑的脚本建模，使用米制坐标，把独立工程路径赋给 BLEND。只加载自己审查过的工程和脚本。工具会检查部分已知扫描资产名称和丢失的贴图，作者仍需复核来源。
3. 先做低采样草稿，检查整张、局部以及相邻视图。反复修正最差机位。保留每次记录和残留合成痕迹。某个必备元素缺失即退回，禁止用黑暗、雾、失焦、噪声、局部修图或调整实拍位姿掩饰误差。
4. 在 `novel` 中补充两台新相机，`key` 分别为 `novel_wide` 和 `novel_detail`。每台还需 `size`（宽、高）、`intrinsics`（四个参数）及 `c2w_blender`（4 × 4），格式同 authoring.json。允许在 `exposure_ev` 中按已见机位 key 记录整幅曝光补偿，上下限为 ±2 EV。保留原始灯光和曝光。

```bash
D="$RUN/author/design.json"
./r2s.sh agent render "$RUN/author" "$RUN/draft.blend" --author "$RUN/draft.py" --design "$D" --draft --output "$RUN/draft" --gpu 0
# 独立检查时也会测量留出帧。需要独立复核时等冻结后再查看结果。
./r2s.sh scan check "$RUN/capture" "$BLEND" "$RUN/measurement"
# 修订设计清单的 revision，并用修订版作者脚本生成 BLEND
./r2s.sh agent render "$RUN/author" "$BLEND" --author "$RUN/final.py" --design "$D" --previous "$RUN/draft" --output "$RUN/final" --gpu 0
```

草稿默认不展示留出图。正式渲染同时冻结内嵌贴图的 `room.blend`，执行全机位检查。检查和渲染需 Blender，渲染另需安装手册中的 Luminis 环境提供 OpenCV。指定 GPU 需要 CUDA，省略 GPU 使用 CPU。草稿 768 像素宽、16 采样，正式 Cycles 2160 像素宽、最高 288 采样、16 次反弹。处理线性 BGR 后按原图比例输出 1536 像素宽图像。

- `review.html` 是离线单文件。实拍和渲染使用同尺寸、同一套 JPEG 质量 94、4:4:4 编码。支持切换机位、放大、随机左右盲看、颜色差异和可用的深度热图。分享前确认实拍的授权。
- `geometry/audit.json` 记录工程、贴图和光学投影自检。深度可用时逐 12 像素用 BVH 求交，`metrics.json` 给出覆盖率、重叠区中位绝对误差、P90 和小于 5 cm 的比例。投影误差超过 0.5 px 或已提供深度但重叠不足 100 点会中止。无深度机位标记为 `calibration_only`。
- `review.json` 保留测量与待审状态。参照 [Visual Turing Test](https://github.com/wenhaochai/visual-turing-test) 改写图片任务，复用[相机实现及来源](../third_party/vtt/ORIGIN.txt)。多视角、外部 PBR、GPU 和深度测量属于本项目扩展。这里不计算官方分数。人工检查清单后再独立记录盲选人数、方法与结果，未采集时保留空值。

## 从一个母场景派生两个 X5 工位

先按[统一验收流程](harness.md#基准场景逐项对照)对 final 做独立签收，再派生工位。可只选一个实测工位。派生后逐站审阅 Isaac 传感器图像，再 verify --baseline。

按独立工程实测填写[双工位样例](../examples/rooms/stations.json)。A、B 各自定义一个固定基座。用母场景局部 XY 指定桌面中心 `center_m` 和从支撑面指向机器人的外法向 `outward`。尺寸依次为宽、深，`floor_m` 是地面 Z，`height_m` 是桌面离地高度。厚度、横向偏移 `offset_m` 和目标纵向调整 `shift_m` 单位均为米。柜体用 `cabinet`，默认四腿桌。`remove` 按不区分大小写的对象或父级名称前缀移除干扰物。`open_sightline` 默认关闭，打开时仅在派生副本中移除上方和支架后遮挡诊断视线的物体，查看建模日志中的 INSPECTION_OPENINGS 记录。吊柜等真实遮挡可能挡住辅助俯视图，必须查看头部与两腕原图。

```bash
./r2s.sh agent doctor
./r2s.sh agent rigs "$RUN/final" "$SITES" --output "$RUN/rigs"
for SIDE in A B; do
    ORDER="$RUN/rigs/$SIDE/intent.json"
    ./r2s.sh agent plan "$ORDER"
    ./r2s.sh agent build "$ORDER" --output "$RUN/station-$SIDE" --gpu 0
done
```

SITES 为手工核对过的双工位文件，与自动候选 stations.json 格式不同。每处任选三种独立物件，见[物件尺寸与质量](../src/real2sim/rooms/products.py)。支持 `--paper` 指定有许可的纸张纹理。脚本把母场景转到 X5 坐标系，在机器人派生版中将曲线和字体转为网格。碰撞近似仅覆盖工装与操作物，房间其余部分作为视觉环境。复核净空、静置、遮挡及预抓与接触姿态。静置通过仍需独立审图，抓放需另做[动作验证](grasp.md)。

使用 ARKitScenes 自动候选和自定义物件时，可单独调试 `scan intent "$RUN/capture" "$RUN/stations.json" "$RUN/order" --station 0 --world "$WORLD_PY"`。先解决座椅调整，再用受信任的脚本根据 `world_from_capture`、`recipe` 和每个物件的 `prop` 属性构造独立几何。详见[场景工单](harness.md)。
