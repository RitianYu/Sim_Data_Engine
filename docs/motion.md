# 运动执行与物理重放

新任务优先使用 [轨迹工单](grasp.md)。下面的直接执行命令适用于独立支架上的 apple_transfer。观测和动作见[控制协议](protocol.md)。

## cuRobo 单条执行

以下命令使用苹果换碗专用场景。先按[场景手册](harness.md)制作并验收 [客厅工单](../examples/sunroom.json)，将 `APPLE_SCENE` 设为该场景的验收目录。直接从正式库生成 Pick 轨迹见[专家工单](grasp.md)。

```bash
source env.sh
scene="${APPLE_SCENE:?请先设置已验收苹果换碗场景的绝对路径}"
mkdir -p exp_output || exit 1
job=$(mktemp -d "$PWD/exp_output/motion-XXXXXX") || exit 1
./r2s.sh agent verify "$scene"
./r2s.sh motion run "$scene" --planner curobo --gpus 5 6 --hold-ticks 25 --limit 21 --output "$job/run"
./r2s.sh motion replay "$job/run" --output "$job/replay" --gpu 5
./r2s.sh motion verify "$job/run" --replay "$job/replay"
```

## 独立 Teacher 和物理重放

本节只适用于已验收的独立支架客厅任务。先由用户授权独立 Teacher。仓库不自动启动模型。使用新的目录并在可信调度侧执行以下命令。不要把目录、服务器环境、日志或运行参数交给策略。端口只绑定回环地址，用独立端口和受控转发，不能对外网开放。端口本身不验证模型身份。

```bash
source env.sh
scene="${APPLE_SCENE:?请先设置已验收苹果换碗场景的绝对路径}"
mkdir -p exp_output || exit 1
job=$(mktemp -d "$PWD/exp_output/motion-XXXXXX") || exit 1
./r2s.sh agent verify "$scene"
./r2s.sh motion run "$scene" --output "$job/run" --gpus 5 6 \
  --planner gpt --teacher-port 17886 --timeout 420 --limit 50 --hold-ticks 25
./r2s.sh motion replay "$job/run" --output "$job/replay" --gpu 5
./r2s.sh motion verify "$job/run" --replay "$job/replay"
./r2s.sh motion report "$job/run" --replay "$job/replay" --output "$job/review.html"
```

1. 模型通过受限客户端先发 `GET /observe`。只用 `turn` 做传输配对，把 `messages` 的文字、状态和三路图像交给策略。每次 `POST /step` 提交 JSON 对象 `{"turn": i, "reply": {...}}`。reply 为 [六个可检查字段与 action](protocol.md)，动作共 14 个增量。每次只发一个决策，桥接层转换为说明和围栏 JSON，首次接收后冻结。冲突或过期请求不能驱动机器人。返回下一条 user 消息，结束只返回 `{"end":true}`。连接丢失时重读当前轮，禁止猜测执行结果或重复下发。
2. 沿用 SuperManip 图像保留策略。轮号从 0 开始，每 8 轮新建无继承的策略上下文，重新读取完整白名单历史，保留首帧、最近 6 轮图和当前图。文字历史保留状态、decision_summary 和动作。块内连续接收新观测。大消息可由可信传输端按消息索引分批读同一轮，禁止裁图、附加场景线索或跳轮。工具日志及交接信息仅用于审计。发布时另做学生模板复核。
3. `--hold-ticks` 指定全部 14 项均为零时的最短保持时长，单位为 25 Hz 控制周期，范围 1 至 100。显式指定规划器默认 25，原有不带规划器选项的调试接口默认 1。设为 25 时单次显式等待至少 1 秒，公开规则写入当次系统消息。仅可在新 Teacher 会话启动前指定。非零增量及单独开合的控制时序保持不变。此项会改变空动作时间，须与默认配置分列。等待模型回复期间物理时钟始终冻结。
4. `session.json` 记录原场景、版本、动作来源、预算、阈值。每个 `turns/NNNN` 记录观测、消息、提交、决策、命令、PhysX 实测序列、接触和下一观测复核。模型不读 `internal.json`。控制器可能提前停止。保留给定指令及实测值。GPT 每次决策保留一个 macro setpoint，包括微调、纠偏与主动等待。不做二次切分，是否监督单独审阅。
5. `diagnostic.json` 仅核验协议。独立 `replay` 在新 Isaac Sim 进程加载同一场景，从静置开始按顺序下发每次原始 EEF 指令，用新进程的闭环 IK 和实际关节状态驱动。逐步复核时间、接触对、动作状态、关节、驱动、物体位姿和两臂 TCP。位置容差 1 mm，旋转 0.005 rad，关节及驱动分量 0.001（按各自单位）。要求事件时刻与验收项一致。通用 cuRobo Pick 单独保存 250 步的在线静置证据。独立重放的 1,250 步中前 250 步与在线证据一起验收，其余只作自然稳定诊断。其他模式的额外重放保持仅用于诊断。该段写入 `postroll/`，不额外调用 Teacher，不生成训练标签，不回写原始终态，额外诊断不影响原成绩。
6. 以 `motion verify ... --replay ...` 复算后的 `replay/task_report.json` 为准。峰值抬升由苹果相对初始高度计算，净空按苹果真实碰撞代理最低点到随动源碗口平面计算。同臂双指至少同时接触 5 步，允许不超过 3 步的接触间断，夹持离碗并朝目标搬运至少 5 cm。验证松手与开爪、苹果中心位于目标碗内、末 0.5 秒持续无夹指接触、碗支撑覆盖至少 90%、速度峰值小于 2 cm/s、梨保留、双碗不翻倒与双臂回位。所有阈值与源代码见 `tasks/lounge/transfer.py`。重放一致 `reproduced` 可以复现一次失败。只有原轨迹和重放同时满足任务且物理记录一致才有 `task_verified=true`。本阶段始终为 `sft_eligible=false`。独立发布清单另行验证标注、掩码和训练格式。


### 规划、执行和留档

- `motion/planners.py` 统一登记 planner、mode、policy、decision_source。已有 Teacher 记录必须有独立策略与原生动作来源证据。新记录均显式保存选择。两路共用 14 维双臂 Base 增量、25 Hz 控制、250 Hz PhysX、三路同步 RGB、真实接触与同一验收。显式指定 planner 时默认全零动作至少 25 个控制周期，可覆盖。历史无 planner 的接口保留 1 个周期默认值。
- `tasks/lounge/grasp.py` 读取静置后苹果和目标碗的位姿、台面与安装变换。当前适配器为左手俯抓，夹爪沿 Base X 方向闭合，跨中线时倾转，右手留在初始位。目标姿态与开合由任务规则指定。更换场景须复验可达性与碰撞。适配器未覆盖任意抓取姿态搜索或双臂协同。
- `backends/isaac/curobo_worker.py` 在已有 Luminis 环境使用 RoboDojo 随附的 cuRobo MotionPlanner、PyTorch 2.7.0+cu128、PyYAML 和 X5A URDF、curobo_tmp.yml。使用官方包内 IK 与 PRM，逐段选择接近前一关节姿态的有效解，检查每段 100 个关节插值点。该发行包报告版本 0.0.0，依赖随 Isaac Sim 5.1 的验证环境提供，未把仿真依赖装入驱动环境。运行记录在 `run/work/plan/log`。调试中直接调用 plan_cspace 未返回成功解，正式路径采用显式的 IK + PRM。没有使用失败解或声称完成时间最优求解。
- 规划代理覆盖选定臂链、自碰撞、台板包围盒与另一侧停放的手腕。手指、果实、碗沿及其余杂物的完整接触由 PhysX 处理。关节路径经 FK 转为 TCP 路径，按段拟合直线与旋转短弧，按 SuperManip 的 X5 专家配置选择最长合格前缀，位置弦误差 5 mm、旋转 SLERP 误差 0.10 rad，名义步长上限 8 cm 和 1.6 rad，静止阈值 0.12 cm 和 0.015 rad。欧拉增量选短分支。以实测起点重新计算并按 0.1 cm 和 0.01 rad 取整，实发步长可因跟踪误差与量化略有偏差。接触边界固定保留。实际执行逐轮用实测 TCP 计算目标增量，控制器按实测关节闭环 IK。转换可能改变路径，只有最终指令的真实执行和独立重放可以决定任务是否通过。
- `run/work/planning.json` 保存特权输入，`plan/joints.npz` 保存各阶段关节路径，`macros.json` 保存保留的阶段端点、宏目标和夹爪事件。原始苹果换碗任务在接近、下探、闭合、抬升、搬运、放置、张开、撤离、回位后，按规则执行显式零动作直至通过或预算用尽。验收器只终止回合，不向 GPT 或标注器透露内部状态。GPT 保留原生决策边界，不再分段。
- `run/turns/NNNN` 存有动作前观测、三路图片、实际控制与反馈，终态只有观测与结束指令。专家 decision 只有 action。独立物理重放只使用原始增量，无规划器、无目标姿态辅助。接触、事件、时钟、测量、控制与稳定性逐项复算。
