---
name: r2s-motion
description: 为 Real2Sim 已通过场景检查的指定任务规划并验证物理操作轨迹，限定已接入的本体、任务和决策来源。
---

trajectory、dataset 或明确的动作接口测试读取。独立支架 apple_transfer 按 docs/motion.md 操作，保持双臂与三路观测同步。诊断不得充当自主抓放。独立 Teacher 需用户授权，在独立上下文中使用受限观测接口。用 motion replay 和 motion verify --replay 复查，区分 reproduced、task_verified、sft_eligible。先查 tasks 注册表和标定、控制频率及成功判据。没有匹配独立支架与任务的规划器时，报告缺少的适配器，不能换成本体不同的旧实验。prompt 可使用专家。demonstration 还要检验时序标定和重定向先验，见 docs/inputs.md。

已验收的 scene 请求多物体抓放时，先读 docs/grasp.md。根据用户指定的 planner 只读 r2s-expert 或 r2s-teacher，对应流程结束后调用 r2s-verify。专家工单优先使用 agent plan、agent build 和 agent verify。基础命令如下。

从验收后的场景调用 `motion run --planner curobo` 或 `motion run --planner gpt`。遵从用户指定的规划器，保留失败尝试。cuRobo 任务适配器可使用真值，路径转换成 Base 宏动作后执行。GPT 自主操作保留原始决策与同步说明。终点为 trajectory 时在动作与反馈复验后停止。若需 dataset，转到 r2s-dataset，按轨迹的实际来源处理。

用户要求同场景多种抓法或路径时，按 docs/diversity.md 执行 cuRobo 的 motion diversify 和 motion compare。保留同一 scene 与双臂初态，指定历史记录时传 --reference。把期望条数传给 --count，先逐条独立重放，再检查夹角和两段实测路径。只交付完整清单内的 trajectories。数量不足时保留全部尝试，在新目录补测剩余候选，合并比较，不放松门槛。停止在用户指定的交付终点。

GPT 决策对齐 SuperManip Base，遵循 docs/protocol.md 的观测边界。禁用 query_depth，隔离相机内外参、手眼变换、深度及其衍生提示。后端继续保存并检查标定。Think 与动作同步记录，动作前同一次生成六项可见标注和一个动作，历史只放简短说明及动作。按 docs/protocol.md 分开复核视觉证据、动作一致性和预期反馈。禁止事后补写。若已有上下文包含场景精确几何，使用仅接收允许观测的独立策略上下文。验收时检查实际送模内容与工具记录。

原生专家工单入口默认用 Blender 渲染最终轨迹，保留 Isaac 选项。低层 motion run 和 motion report 仍使用原始决策观测。见 docs/trajectory-rendering.md。

按 docs/grasp.md 设置 operation.arm，left 或 right。另一侧保持，须核实所选臂的接触和停止后的稳定性。单臂 Pick 不向训练数据追加静置等待。按 docs/protocol.md 的来源规则处理真机示范、连续专家路径和 GPT 自主轨迹。GPT 每轮即一个 macro setpoint，禁止二次切分、合并或用实测差值代替动作。

逐段检查接近、接触、抬升、移动、释放与稳定。禁止绑定载荷或脚本搬运。记录控制和实际反馈，验证基座、双臂 EEF、相机和接触。失败保留原证据，修改规划后重新仿真。
