---
name: r2s-dataset
description: 从通过 Real2Sim 轨迹验收的真实执行生成同步相机、动作和双臂测量标签并核验交付。
---

仅 dataset 读取。按 docs/episode.md 校验轨迹、相机与时间映射，确认任务实现支持释放。按 docs/trajectory-rendering.md 复用专家已绑定的 25 Hz 三路 RGB。默认 Blender，可选 Isaac。独立专家重渲时在 prepare 传 --dense。在线策略保留其原始观测。逐帧验证关节、基座系双 EEF、夹爪、视角、动作与时间。记录真实样本数和缺失项。标签限可观察的阶段和意图。不要用 probe、设计视角或其他回放填补缺帧。

正式训练集按 docs/labels.md 的“正式训练集命名”交付。新批次由协调者调用一次 `labels reserve --task 任务名`，有指定发布名时追加 `--name 发布名`，否则按任务自动递增版本。优先采用指定任务名，默认按语义选用 `General_Pick`、`General_Pick_And_Place` 等名称。同批追加 Think 或同轨对照时核对并沿用原版本，不能重复分配或覆盖文件。生产批次随机后缀只用于追溯。

先读 docs/labels.md。使用 `labels prepare` 从已验收的运动目录识别轨迹来源，不询问标注方案。默认 `--styles detailed --profile think`。长度只能选 detailed、compact 或 both，数据形式单独选 think、fast 或 paired。both 保留两份各自独立的 Think 对话，禁止按步混合。Fast 只监督动作。both 和 paired 一起用时只添加一份 Fast。专家任一请求版本不合格时报告缺失步骤，不擅自改成另一种长度。

- 返回 predict 时，向每个授权的独立上下文仅发送当步公开包。全部预测封存后用 `labels reconcile --predictions` 构造第二轮，另一个独立上下文根据相同观测、预测和当前专家指令生成说明。不得用动作编造依据或用后续信息改写当步观察。封存后检查意图一致率。逐步与整轨分别验收，缺步不能放行整条专家 Think。
- 返回 online 时，封存 GPT 决策时的原始记录，不能补写或替换。复核不合格轮的监督掩码。禁止把它送入专家标注步骤。
- 两路均先冻结，再用 `labels review-inputs` 分离画面和待审说明，独立审阅。标注者不可读取审阅材料、特权状态、轨迹长度或未来观测。只用同一次执行补齐 25 Hz 三路 Path Tracing 图像。按 `labels export` 选择输出，`labels verify` 验收。初始预测、专家提示、对齐备注和审阅结果都不进入训练对话。
