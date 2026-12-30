# 轨迹标注与 SuperManip 数据导出

用户选择[规划器](motion.md)和交付内容。`labels prepare` 读取已验收轨迹中的实际决策来源，自动确定后续步骤。无需填写标注方法。终点为 `trajectory` 时无需执行本页。

| 决策来源 | 说明从哪里来 | 下一步 |
| --- | --- | --- |
| cuRobo 专家 | 独立预测操作意图，封存全轨预测，再对照专家当步指令生成说明 | 逐步审阅和整轨验收 |
| GPT 自主操作 | 使用执行动作前已经记录的原文，保留原始决策边界 | 逐步审阅和监督掩码检查 |

## 用户可以选择的输出

选择说明长度用 `--styles`，每次填一个值。选择是否包含说明用 `--profile`。省略参数时使用 `--styles detailed --profile think`。

| `--styles` | `--profile think` | `--profile paired` | `--profile fast` |
| --- | --- | --- | --- |
| `detailed` | 详版 | 详版和 Fast | Fast |
| `compact` | 短版 | 短版和 Fast | Fast |
| `both` | 详版、短版 | 详版、短版和一份 Fast | 一份 Fast |

一条轨迹的各份对话使用相同的任务、三路 RGB、双臂状态、夹爪状态和动作记录。每个 Think 对话全程只用一种长度。`both` 保留两份独立对话，共用图片。两份说明不拼接，也不在步骤间切换。训练和验证划分按原轨迹分组。

Fast 直接监督原始 JSON 动作，`enable_thinking=false` 且助手消息没有 `reasoning_content`。它不改变机械臂速度、仿真频率、决策边界或轨迹长度。只要 Fast 时，长度选项对样本内容没有影响。配对导出每条轨迹只生成一份 Fast。

SuperManip 的分组训练读取每条记录的 `loss_group`（think 或 fast），`train_lengths.npy` 与对话逐行对应，包含展开图像后的精确 token 数。使用 `preserve_thinking=true`、`reasoning_effort=low` 和 `require_full_episodes=true`。要启用逐 token 统计，用 `loss_groups=[think,fast,qa]`，不要求同一小批含全部分组。使用训练环境的 verl 处理器加载多模态位置编码。建议在工作目录关闭懒索引或独立缓存索引，避免给只读发布目录增加缓存文件。场景工单的样本名包含场景、任务、物体、臂侧与候选编号。两份标签在同一训练或验证分区，一条轨迹只统计一次。

输出在 `<输出目录>/<长度选项>/sft/base/train.jsonl`。选 `both` 时两条 Think 记录的 ID 分别以 `#detailed#think` 和 `#compact#think` 结尾。单一长度保留 `#think`，Fast 保留 `#fast`。

- `--image-width` 可选 288 或 640，默认 640。`--limit` 默认 16384 tokens。超出上限即拒收，禁止静默截断。最终导出使用用户指定的形式，失败时保留诊断，不擅自改输出要求。

## 正式训练集命名

正式入口统一为 `$R2S_DATA/<任务名>/<发布名>/`。把生产批次 ID 和实际条数写入清单，便于追溯。任务名和发布名按以下规则确定。

1. 优先使用用户指定的名称，保留大小写。未指定任务名时按任务语义取英文名，单词首字母大写并用下划线连接，例如 `General_Pick` 和 `General_Pick_And_Place`。
2. 每个任务独立编号。未指定发布名时从 `v1` 开始，取该任务已有数字版本最大值加一。自定义名称不占用数字版本，形如 `v10` 的名称按数字版本计入。已存在的指定名称不可覆盖。
3. 新批次由协调者调用一次 `labels reserve`，把返回的完整路径发给本批所有工作进程。在同一批轨迹上补充 Think 或对照集时沿用已有目录，核对原始轨迹 ID 和数据来源。改变已发布样本、指令或动作时另建版本。
4. 训练形式和说明长度独立于版本。分开交付时用 `fast/sft/base/`、`think/detailed/sft/base/` 和 `think/compact/sft/base/`。各自保留 `train.jsonl` 和对应的 `train_lengths.npy`。经校验一致的图像放在版本内的 `shared/images/`，用相对软链接引用。严格同轨实验用 `comparisons/`，各组的轨迹、观测、指令和动作必须一致。

```bash
# 两种方式任选一种。命令成功后打印新建的空目录。
./r2s.sh labels reserve --task General_Pick
./r2s.sh labels reserve --task General_Pick_And_Place --name Shelf_Pilot
```

`reserve` 只分配目录。下文的 `labels export --output` 仍写入新的工作目录，`labels verify` 负责检查原始导出。发布训练文件前再核对每一行与长度索引、图片、监督掩码和验收记录的对应关系。报告实收数、排除项与尚未完成的复核。

## 入口

在仓库根目录运行。`src` 是同一个成功轨迹的运行目录，包含 `run` 和 `replay`。`job` 必须是新的输出目录。将 MOTION_DIR 设为所选候选目录，必须包含实测和独立回放。

```bash
source env.sh
export PYTHONPATH="$PWD/src"
src="${MOTION_DIR:?Set MOTION_DIR to an accepted candidate directory}"
mkdir -p exp_output || exit 1
job=$(mktemp -d "$PWD/exp_output/labels-XXXXXX") || exit 1
./r2s.sh motion verify "$src/run" --replay "$src/replay"
./r2s.sh labels prepare "$job/source" --source "$src"
```

新专家工单自动找到入选候选对应的 `ORDER/rgb/episode-NNNN`，将目录和帧清单摘要写入 `index.json`。单独重渲时将上述 prepare 命令加上 `--dense "$rgb/episode-0000"`，确保来源对应本候选。未接入自动成像的独立专家目录若要使用 Blender，先按[渲染指南](trajectory-rendering.md)生成该目录，再 prepare。未绑定时标注读取原始在线图，导出限 Isaac 模式。GPT 自主决策不能传 `--dense`。

### 返回 online

令 `final="$job/source"`，执行下方封存与审阅步骤。短版保留动作前的 `decision_summary`，详版由当时的 `visual_evidence`、`uncertainty` 和 `intent` 原文组成。保持原始六项说明、动作和时序，不再切分、补写或根据结果改动。该目录不能接受外部回复。

### 返回 predict

可信调度器按轮将 `source/packets` 的单个输入发给授权的独立上下文。每轮只能看到公开任务和动作约定、截至 t 的三路 RGB 和实测双臂状态、过去的指令与已发生的反馈。使用 SuperManip 的图像保留规则。独立记录可见事实、变化、历史反馈、进度、不确定性、剩余目标与约束，再给出一步操作建议和两臂意图。不得要求精确动作数值。

两次标注每步均使用全新上下文。标注者不能访问目录、轨迹总长度、未来观测、后续指令、当步执行结果、接触、深度、标定、物体真值、规划阶段、验收材料及回放页。禁止读取其他步的标注。默认流程不会发起在线模型调用。明确授权的批量标注可选[独立推理客户端](inference.md)，仍执行下列封存与复核。

使用 `labels submit` 按实际轮号提交已获授权的独立回复。每轮 JSON 的字段以当轮输入中的格式约束为准。也可由可信调度器通过 `"$SIM_PY" -m real2sim.labels.desk "$dir" --port "$port"` 在回环地址启动一次分发，给每轮分配独立句柄。desk 已接收的回复无需再 submit。每轮只能提交一次，所有预测封存前不能创建最终标注包。

```bash
# 第一次标注，每步提交一次
./r2s.sh labels submit "$job/source" --turn "$i" < "$prediction"
# 全部完成后执行一次
./r2s.sh labels seal "$job/source" --author "$predictor"
final="$job/final"
./r2s.sh labels reconcile "$final" --predictions "$job/source"
# 第二次标注，每步提交一次
./r2s.sh labels submit "$final" --turn "$i" < "$reply"
```

第二轮从已封存的记录定位原轨迹。只向标注者增加同一步冻结的预测、当前专家 Base 增量及其运动概要和意图差异。独立核对原始观测。动作仅能证明操作意图，不能证明对准、接触、稳定、净空或动作必要性。可中性描述视觉上无法解释的调整，禁止为动作虚构理由。输出 `compact`、`detailed`、条件式 `expected_feedback` 及审阅专用的 `alignment_note`。对于无依据的因果连接也应拒收。

## 封存和独立审阅

`author`、`judge` 与 `sequence_judge` 记录真实标注者和独立审阅者。新建审阅目录。审阅输入只在封存后生成，不能回流到标注器。先查看 `observations` 中的历史、当前图像和状态，再打开同一步 `labels` 中的说明和指令。独立的整轨审阅者读取 `sequence.json` 验证时间一致性。最后由验收者单独打开 `feedback` 对照预期反馈和执行后的实测观测，不能回填文本。

```bash
./r2s.sh labels seal "$final" --author "$author"
./r2s.sh labels review-inputs "$final" --output "$job/review"
./r2s.sh labels review "$final" --reviewer "$judge" --file "$step_review"
```

逐步审阅文件每行按顺序记录零起始轮号、短版评分、详版评分、预期反馈结果、排除位、专家专用的两组评分、理由。示意行如下。

```text
0 220 221 U 0 HVP=x22 BASIS=GG 左腕有遮挡，描述保留对准的不确定性。
```

- 两版各三位评分依次为可见证据（0 不支持、1 相容、2 明确）、动作意图（0 冲突、1 不完整、2 一致）和是否包含有效的比较、纠偏或检查线索（0 或 1）。证据至少 1、意图 2、执行到位且排除位为 0 才可放行。预期反馈用 M、N、U 分别表示符合、未符合和无法判断。未达到预期不直接否决有依据的试探。
- 专家必须提供 HVP，依次检查历史反馈、当前视觉、任务进度。0 表示错误，1 表示部分支持，2 表示具体正确。首步无历史用 x。专家还必须提供 BASIS，先短版后详版。G 表示有依据，U 依据不足，C 与画面矛盾，A 为动作添加无依据的视觉理由。只有 G 可以放行对应版本。
- 检查夹爪开合、保持和手腕旋转。不要从单个欧拉角增减猜测指尖的空间方向。预测分歧本身不否决标签。独立预测、专家提示、预期反馈字段、对齐备注及审阅材料都不能出现在训练对话中。

仅专家轨迹还需执行整轨复核。`sequence_review` 是 JSON 对象，只含 `compact` 和 `detailed` 两个键，各对应 `{"coherent": true, "note": "独立审阅理由"}` 形式的实际判定。逐步合格、时间连贯且任务重放通过才能导出整条专家 Think。请求 `both` 且需要 Think 时，两个版本必须分别整轨通过。任一版未通过则报告对应步骤，不拼接、不自动降级。专家 Fast 独立检查动作质量。GPT 自主轨迹两种长度分别保留不合格步骤作为历史并屏蔽其监督。GPT Fast 仅监督至少一版通过动作与证据检查的步骤，不携带说明。

```bash
./r2s.sh labels episode "$final" --reviewer "$sequence_judge" --file "$sequence_review"
./r2s.sh labels alignment "$final"
```

意图一致率按双臂共同命中计算，比较保持、夹爪开合、主方向及有无相反或多余方向。纯旋转与保持分开。严格指标还要求覆盖达到最大轴幅度四分之一的次要方向，并识别任一角度增量达到 0.08 rad 的转腕。另报剔除双臂保持后的统计。独立预测基于真实专家历史，不能作为自主操作成功率。

## 补渲、导出与复验

绑定过的轨迹使用原清单指向的目录，禁止在封存后换图。未绑定的旧记录或在线决策可以使用同一次执行验收过的 Isaac 图，缺失时使用显式 Isaac 模式补渲。

```bash
dense=$("$SIM_PY" -c 'import json,sys;print(json.load(open(sys.argv[1])).get("dense",""))' "$final/index.json")
if [[ -z "$dense" ]]; then
  dense="$job/dense"
  "$SIM_PY" -m real2sim.labels.dense "$src" "$dense" --gpus "$gpu" --renderer isaac
fi
./r2s.sh labels export --episode "$final" "$dense" --profile paired --styles detailed \
  --output "$job/paired" --limit 16384 --image-width 288 \
  --python "$R2S_PROCESSOR_PY" \
  --checkpoint "$R2S_CHECKPOINT"
./r2s.sh labels verify "$job/paired"
```

所有决策图保留原始记录。按实测 250 Hz 记录每 10 个物理步取一次，Blender 为每个采样点独立出图，预测、对照、评审和训练导出按同一实测步取决策图。Isaac 模式复用原决策点与终态图，中间帧由 Path Tracing 16 spp、6 次反弹补渲。检查各帧时钟、关节、双臂实测 EEF、夹爪、基座、三机矩阵、渲染设置与文件内容。终态和中间帧不制造额外决策。

保持 SuperManip Base 消息格式，source 为 real2sim。状态在前，每个标签紧邻对应图片。每轮三个视角、一个原始动作、至多一份可见说明。离线输出全对话，推理保留策略单记在 turns.jsonl。只在助手目标位置计算损失。独立 Conda 进程使用 Qwen3.8-27B 本机原生处理器和模板，preserve_thinking=true，reasoning_effort=low，检查展开后的图像 token、先前说明与动作、跨第 8 轮生成前缀、标签掩码和字节对编码边界。以提示和响应分段编码，避免空说明处的连续换行跨过监督边界。回解必须逐段匹配。超出指定上限即拒绝，不截断。不导入外部仓库代码。已核对模板和实际处理器，尚未启动 SuperManip 训练或评估模型收益。
