# 原生 X5 三路轨迹渲染

从仓库根目录执行。先按[轨迹工单](grasp.md)选择已经签收的场景、任务和空闲 GPU。默认后端为 Blender Cycles。只改变最终轨迹 RGB 时无需重新运行物理仿真。保留原始场景、实测记录和独立重放。

## 一次执行和两种输出

```bash
source env.sh
mkdir -p exp_output
job=$(mktemp -d "$PWD/exp_output/trajectory-XXXXXXXX") || exit 1
order="$job/order"
./r2s.sh agent plan examples/trajectory.json
./r2s.sh agent build examples/trajectory.json --gpus 0 1 --output "$order"
./r2s.sh agent status "$order"
./r2s.sh agent verify "$order"
./r2s.sh agent trajectory-videos "$order/rgb" --output "$job/blender-videos"

# 用同一次实测单独导出 Isaac 版本，以下两张卡均为渲染卡
./r2s.sh agent render-trajectory "$order" --renderer isaac --gpus 1 2 --output "$job/isaac"
./r2s.sh agent verify "$job/isaac"
./r2s.sh agent trajectory-videos "$job/isaac" --output "$job/isaac-videos"
```

- 直接交付 Isaac 版本时，在第一条 build 命令追加 `--renderer isaac`。build 仍按物理、在线渲染的顺序传卡对。独立回放通过后，使用每对的第二张卡分摊离线帧。按实际资源选卡。场景工单仍用 `--gpu`，不接受轨迹渲染选项。
- `agent render-trajectory` 接受已验收的专家轨迹工单，省略后端时使用 Blender。只读取已入选记录。渲染和视频导出均要求在 exp_output 下写新目录。旧工单可以单独渲染，历史验收记录保持原意。
- 低层 `motion run` 与 `motion report` 保留决策时的原始图。独立候选含 run 和 replay 时，可用 `PYTHONPATH="$PWD/src" "$SIM_PY" -m real2sim.labels.dense "$candidate" "$job/episode" --gpus 1`。选填 `--renderer isaac`。专家重渲后在首次 `labels prepare` 加 `--dense "$job/episode"`。在线 GPT 的训练输入必须保留当时的观测。详见[标注与复验](labels.md)。
- `trajectory-videos` 先复验源目录，再为每个 episode 导出 cam_head、cam_left_wrist、cam_right_wrist 和横排 three_views 四份 MP4。解码核对分辨率、帧数、帧率及五个采样位置的像素。视频只供浏览，交付依据为独立无损 PNG。

## 验收边界

先执行 Isaac Sim PhysX、接触与稳定性检查、控制器与实测位姿核对、独立重放、任务与候选选择。静态场景签收、物理和轨迹阈值不因后端变化。渲染读取同一份实测状态，不插值，不生成新动作。原生 X5 以 250 Hz 记录，静置后从第 1500 步起每 10 步一组，含终态。每组为 640 × 480 头部、左腕和右腕三张 PNG，25 Hz。旧的 500 Hz 桌装流程单独见[数据契约](episode.md)。

| 项目 | Blender 默认 | Isaac 可选 |
| --- | --- | --- |
| 成像 | CUDA Cycles，32 spp，最多 16 次反弹，去噪，使用源场景曝光 | Path Tracing，16 spp，6 次反弹，检查采样限制 |
| 资产 | 读取可编辑母场景与工位变换，或直接读取 environment.blend。加载工位可操作物 | 使用已验收的 Isaac 工位与原生材质 |
| 机位 | 重算实测 FK、link6 挂接和世界变换，检查 Blender 投影。VTT 相机保留标定网格，不加镜头变形 | 保留在线决策和终态图，按原状态补齐间隙 |
| 约束 | 要求独立支架、X5 可视网格和对应的 item_ 物体根。机器人几何取自已签收 USD，着色器做外观近似 | 适合只有 USD、缺少可编辑物体或要求原生材质的情况 |

两个引擎的阴影、金属高光和纹理细节可能不同。检查实际画面，尤其是夹爪近景与头部背景。缺失 Blender 源、标定错误、渲染失败时直接报错。修复后用新目录重新渲染，或明确指定 Isaac。独立重渲不修改原失败工单的状态。

## 复验与故障定位

新轨迹工单的 `trajectory.json` 记录物理选择和期望的后端。`agent status` 同时显示 RGB 子阶段。只有 `agent verify ORDER` 成功才表示整单完整。渲染中的父级 trajectory 仅表示物理选择已完成。单独重渲使用 `agent verify RGB`。两者都复验来源、实测数组、逐帧标定与相机矩阵、渲染设置、PNG 文件及摘要。

`rgb/render.json` 将每条入选轨迹映射到一个 `episode-NNNN`。其中 `frames.json` 记录来源、时间、后端、帧索引和摘要，`measured.npz` 与 `calibration.json` 保存实测和标定。逐帧读取 `rgb/NNNN/frame.json` 和同级三张图片。排查故障先看子目录 status.json 和工作日志。Blender 线性 EXR 以及 Isaac 补帧分片保留在工作目录。硬件运行时间取决于卡数、已复用帧和场景。标注与训练发布仍需另行验收。
