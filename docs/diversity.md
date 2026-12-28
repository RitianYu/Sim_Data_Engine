# 同一场景生成多条 cuRobo 抓放轨迹

用户给定一个已经通过 scene 验收的场景和期望条数。到 trajectory 停止。按操作工单选择目标，未指定操作时使用苹果换碗。单次 `motion run --planner curobo` 保留原路线。GPT 规划器及标注流程不受此功能影响。

## 使用

在 Real2Sim 根目录运行。先确认可用 GPU，每对依次为物理和渲染。示例给出两个并发工作进程组，只有一对空卡时可以串行运行。

以下命令使用苹果换碗专用场景。先按[场景手册](harness.md)制作并验收 [客厅工单](../examples/sunroom.json)，将 `APPLE_SCENE` 设为该场景的验收目录。直接从正式库生成 Pick 轨迹见[专家工单](grasp.md)。

```bash
source env.sh
scene="${APPLE_SCENE:?请先设置已验收苹果换碗场景的绝对路径}"
mkdir -p exp_output || exit 1
out=$(mktemp -d "$PWD"/exp_output/diversity-XXXXXX) || exit 1
./r2s.sh motion diversify "$scene" --variants 0 1 2 3 4 5 --gpus 0 1 4 5 --output "$out/batch"
./r2s.sh motion compare "$out/batch" --count 5 --output "$out/selection.json"
PYTHONPATH="$PWD/src" "$SIM_PY" tools/review/diversity_review.py "$out/selection.json" "$out/review.html"
```

- `--variants` 控制候选预算。编号 0 是原始直接路径，1–10 分别为 +12、−12、+24、−24、+6、−6、+18、−18、+30、−30°。编号用于复现，用户只需描述任务、希望变化的因素和目标条数。单条也可以在 `motion run --planner curobo` 加 `--variant 3`，之后仍要 replay 和 verify。
- 每个候选在独立目录下依次执行 run、replay、verify。命令异常时批次保留所有日志和 status.json，其他候选继续，批次最终非零退出。检查失败原因，基础设施故障换可用卡，在新目录用同一编号重跑。物理未过或路线重复时改用未尝试的编号。
- `compare` 接受一个或多个批次目录。指定 `--reference 上一次的run目录` 可以核对历史初态，默认使用首条有在线结果的记录。混用场景版本、动作预算或初态会报错。计入全部启动成本，相同编号最多入选一次。数量不足时仍写出部分结果，并以非零状态退出，不降低门槛。
- 补测示例。保持相同场景和动作上限，汇总时包括原失败批次。报告文件必须为新路径。

```bash
./r2s.sh motion diversify "$scene" --variants 6 7 --gpus 0 1 --output "$out/more"
./r2s.sh motion compare "$out/batch" "$out/more" --count 5 --output "$out/selection-next.json"
```

## 生成与验收

1. `tasks/lounge/grasp.py` 从同一静置场景计算苹果中心和目标碗口。预抓前的中间点、夹爪偏航、出碗高度、搬运中间点与过渡姿态按编号共同变化。路径侧偏沿各段水平连线的法向，幅度上限 63 mm。保留近竖直下降、抓住后垂直抬升、在碗口上方转腕、倾斜放下和回位。当前是有限的俯抓候选集。未覆盖任意物体抓取生成、侧抓或双臂协作。
2. `motion/expert.py` 和 cuRobo 独立求解每段 IK + PRM，校验关节连续性、FK 和目标误差，转换为 Base 宏动作。保持原有场景碰撞近似。碗、苹果和梨的真实接触、转运稳定性以 PhysX 为准，不绑定物体。用原生动作接口执行并记录同步三路 RGB、双臂状态和夹爪反馈。会话记录包含可复算的参数，核验时重新生成规划请求。
3. `motion/batch.py` 对完整在线记录在新 PhysX 进程中重放原动作。`motion/diversity.py` 重验任务报告和初态，对齐关节与驱动、物体位置与四元数、基座、双臂 EEF、相机和夹爪，初态逐元素绝对偏差不超过 1e−6。只有 `task_verified=true` 才有资格入选。[完整物理验收](motion.md) 保持不变。
4. 在 250 Hz 实测 Base EEF 上比较。双指持续夹持起点的偏航按 180° 对称折算夹角。接近段从初态至闭爪指令，搬运段从开始抬升至开始放下。两段各按弧长均匀重采样 101 点，计算对应点三维距离的均方根。额外输出不含竖直抬升的横移段。任意两条都须满足夹角 ≥ 5°、接近 RMS ≥ 10 mm、搬运 RMS ≥ 10 mm。门槛是本轮数据筛选选择，与 PhysX 的成功标准分开。
5. 从全部合格候选中优先取满足两两差异约束的最大子集，至多取请求条数，同等大小按编号字典序确定。只有 `totals.complete=true` 时交付 `trajectories` 列出的 run 目录。每个同级 replay 目录有独立 task_report.json。`attempts` 包含失败、仅物理通过和入选三类记录，`pairs` 保存逐对差异，`selected` 为编号。SFT 准入仍需单独标注及验收。
