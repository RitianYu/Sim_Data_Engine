# Blender 视觉资产

新房间由智能体或用户编写建模程序，设计、灯光、资产分层和迭代由创作者负责。独立支架的 scene 工单看[场景手册](harness.md)。只交付房间时用 Blender 对照实拍检查源工程。若包含原生双臂工位外观，另须下述静态复核。无需运行物理仿真或生成轨迹。

## 所有基准的共同标准

新建任务按[统一工作流](harness.md#基准场景逐项对照)管理母场景与工位验收，使用独立审图者和原始视图逐项确认。

用 `agent brief --request` 建立环境参考包，或用 `agent demo` 建立[操作示范参考包](demonstration.md)。按[基准场景制作与验收标准](visual-brief.md)对照实拍并完成至少两轮 Cycles，独立逐图评审后用 `agent verify` 复核。示范成片须另审源片画面、动作与时间一致性。交付原生工位外观须检查 USD 和多姿态三机图。

## 定稿复核

交付 scene 时，每个 Blender 场景定稿后将对应版本的 USD、材质、灯光和机器人装配在 Isaac Sim 中，用 Path Tracing 至少实渲一轮。保持固定基座和三机标定，对修订前后使用相同的一组静态姿态，查看并保留头部与左右腕原图，按相机记录操作物、支撑面、机械臂与夹爪的观察结果和不可见项。修订外观后复渲。继续做到 scene 时直接复用同版本的三机实渲图。

这是智能体的视觉复核要求。下方旧配方的 visual 命令只检查 Blender 侧，不能替代 Isaac 实渲。无法复核时明确列出缺少的视角或导出问题，标记待复核。

以下为限定的桌装配方复现命令。

## 复现和检查

在 当前仓库根目录 执行。选择一张可用 GPU。保持固定基座及两个机械臂安装点。相机参数与配方标定一致。允许为不同任务选取不同的双臂初始关节角。

```bash
./r2s.sh recipe inspect tests/fixtures/recipes/lounge.json
mkdir -p exp_output || exit 1
run=$(mktemp -d "$PWD/exp_output/lounge-XXXXXXXX") || exit 1
./r2s.sh recipe run --reproduce-table-mount tests/fixtures/recipes/lounge.json --inside "$run" --through visual --preview draft --gpus 1
episode="$run/episode"
```

省略 `--preview` 只生成源工程、几何和描述。可对没有预览的工程执行 `./r2s.sh recipe resume "$episode" --through visual --preview draft --gpus 1`。draft 用于构图与外观迭代。final 仍是静态设计图，五个客厅辅助视角为 1920 × 1280，三台传感器为 640 × 480。自适应采样上限分别为 96 和 48，使用 Cycles CUDA 和 OpenImageDenoise。检查用的 review_ 相机不加入机器人标定。

1. 查看 preview 中所有传感器图和辅助图，以及 settings.json 和 checks.json。核对物体数量、内容物归属、尺寸、几何支撑、遮挡、材质、光照和机位。分清仅从辅助镜头可见的问题。
2. 需要修改时记录观察，例如 `./r2s.sh recipe review "$episode" --decision revise --notes '杯口封闭，需要去除装饰环端盖'`。修改相应模块，在新目录重建。保留旧目录和图像。若建模或预检报错，查看 work 内日志，修复后新建目录。
3. 定稿前用 `--through visual --preview final` 在新目录运行，并再次看图。用该目录执行 `./r2s.sh recipe review "$episode" --decision accept --notes '写下实际观察到的结果和限制'`。不能覆盖历史决定。只有图像与几何记录相符、通过检查并确认的版本可以通过 `./r2s.sh recipe verify "$episode" --visual`。这一命令不写训练发布清单。
