# 独立模型客户端

服务器准备证据、生成允许模型看到的输入、收取回执并决定是否通过。客户端只负责图片内存缓存、调度和已授权的模型调用。普通建模、验收、准备、查看状态和离线复验都不触发外部请求。外部资产生成和感知工具仍默认关闭。

## 专家标注

先取得使用指定模型处理该批公开观测的授权。服务器和客户端使用同一版协议。在服务器按下列格式创建 JSON 清单，每行对应一个已通过物理重放的 cuRobo 轨迹目录。不要传稠密视频、预览图或尚未验收的场景。

```json
[
  {"id":"pick_01","source":"/absolute/path/to/candidate"}
]
```

每个 source 下应有 run 和 replay。可附带 instruction，只接受原始任务文本或经核验的 Pick 公开表述（仅对象名和保持时长）。模型输入和后续训练导出使用同一文字。每个测试使用独立新目录。大批任务分成多个小队列，每个队列按整轨在各阶段同步封存。建议先用一条轨迹检查完整协议。

```bash
./r2s.sh inference prepare "$QUEUE" --manifest "$INPUTS" \
  --provider tokenlink --model gpt-6.3-astra --effort low --review-effort low
./r2s.sh inference status "$QUEUE"
./r2s.sh inference plan "$QUEUE" --parallel 8
```

将最后一条命令输出的 JSON 数组保存到客户端的私有计划文件。可合并多个计划，客户端按数组顺序执行，预算共享。计划包含队列路径、执行模式、并发上限和锁定输入及模型参数的摘要，不含密钥与图片。切换模型或推理强度需新建队列。只有预测压测使用 `--predict-only`，它不会生成可交付标签。

### Mac 端

只需同一版本的 client 目录和 Python 3.9 或更新版本。无需 Isaac Sim、CUDA 或服务器的 Python 环境。可从可信工作区直接运行 client/run.py，或在独立环境安装 client 包后使用 r2s-client。使用已验证主机密钥的 SSH 别名，确保无交互式口令提示。服务器与客户端不需要对外监听端口。

```bash
/usr/bin/python3 -I -B client/run.py \
  --host "$SSH_ALIAS" --repo "$REMOTE_REPO" --plan "$PLAN" \
  --provider tokenlink --model gpt-6.3-astra --prompt \
  --stop "$PRIVATE_DIR/STOP" --max-requests 300 --allow-live
```

只有在用户指定的范围内运行。客户端按计划主动拉取，在本机发出模型请求。不要把凭证通过 SSH、命令参数、任务清单或 Git 传递。TokenLink 仅支持经授权的 Mac。默认用 low，其他档为 medium、high、xhigh。标注强度控制预测及说明生成，审阅强度独立配置。检查回执的 echo_effort，缺失表示服务未回显。推理强度与 detailed、compact、both 的监督配置相互独立。

- `--prompt` 只在终端输入一次。可选 `--save-keychain` 保存或更新本机 Real2Sim.TokenLink，后续用 `--keychain`。
- 用户明确选择明文时，可直接使用 Git 工作树外的个人工作区根目录，目录须归本人所有且组和其他用户不可写（例如 755 或 700），首次用 `--save-file /absolute/private/tokenlink.txt` 创建 600 文件，已有文件不会覆盖。后续用 `--credentials-file /absolute/private/tokenlink.txt`。文件内为含 username、subscription、region、api_key 的 JSON 对象，同账户程序仍可读取。不要将文件打包、同步、上传或打印到日志。
- 不带上述选项时，从进程环境读取 TOKENLINK_USERNAME、TOKENLINK_SUBSCRIPTION、TOKENLINK_REGION、TOKENLINK_API_KEY。无需调整 Codex 登录或配置。
- 在 Mac 上可用 `--background-log /absolute/private/new.ndjson` 启动独立 TokenLink 队列进程。日志只记调用状态、耗时、用量与内存，密钥不放在命令行中。保持 Mac 在线且不休眠。

可在 Mac 上运行 `/usr/bin/python3 -I -B client/report.py /absolute/path/to/new.ndjson`，读取单次启动的日志。无需凭证，支持执行中查看。表中 service_s 是各阶段调度和请求的总墙钟时间，elapsed_s 包括传输、准备和服务端复核。峰值 rss_mib 含 SSH。用量为实际返回的输入加输出，含格式重试，缓存和推理 Token 已分别包含在输入和输出内。无用量回执的网络错误无法估算计费。completed 表示队列完成，passed 是整轨验收计数。续跑只统计本次新增消耗，验收按完整队列计算。

### 其他服务

- 两端指定 `--provider openai-compatible --model MODEL_ID`。兼容 Qwen 等支持多图的 Chat Completions 服务。客户端另传 `--base-url http://127.0.0.1:PORT/v1` 或指定 HTTPS 前缀，按需设置 R2S_CHAT_KEY。服务未声明支持推理强度时，准备队列用 `--effort default --review-effort default`，不发送该参数。必须返回请求的模型名、请求 ID、正数输入输出用量及单条公开答案。上线前核验真实服务模板和多图顺序。禁止以模拟服务的测试结果代替模型质量评测。
- 两端指定 `--provider codex --model MODEL_ID` 使用单次隔离 CLI。客户端通过 CODEX_APP_RUNTIME_CLI_PATH 指定绝对路径。图片用 FIFO 传递。信任边界内只接受一次公开回答，不接受工具执行。使用小并发并单独核算 CLI 额度。

## 封存、恢复和验收

1. predict 仅使用任务、历史动作、截至当前的观测和状态。三幅图像依次是头部、左腕、右腕。输入包中的 attachment_index 对应相同次序的图片。每次请求使用独立上下文。
2. 预测全数封存后，reconcile 才获得该步独立预测、当前专家动作和结构化差异，输出双版说明及独立审阅字段。禁止从动作反推视觉事实。
3. judge 独立评价每步的证据、意图、历史反馈、视觉、进度和虚构依据。feedback 在封存后单独核对已发生的后续观测。sequence 独立审阅整轨，三类审阅均不能回流到标注器。具体规则见[标签协议](labels.md)。
4. 每个接收结果按阶段、轨迹和步号写入 receipts。服务器校验输入摘要、图片顺序、模型、回执 ID、用量、回答结构和阶段封存。每队列只允许一个写入者。全部请求返回不等于质量通过。按 complete.json 的 passed 逐轨报告 compact 与 detailed，并检查 jobs/ID/final/episode.json 和 review.json。两版必须分别通过才能交付 both。
5. 在服务器运行 `./r2s.sh inference verify "$QUEUE"` 复核完整性。按 [labels export](labels.md) 使用已通过的 jobs/ID/final 和同轨 dense 目录。复验不会触发模型请求。诊断队列和未通过的结果不得进入训练集。

在本地创建指定的 STOP 文件或在队列内创建 PAUSE 可停止新派发。保留已返回结果。限流退避两次，格式不合规最多再尝试一次。遇到断线或不确定回执时，先检查 transport.jsonl 和 receipts，避免重复计费。核实后按剩余额度重启同一份计划，已确认回执会复用。并发上限为 64，非服务配额承诺。默认每个阶段的 JPEG 及提示数据上限为 128 MiB，HTTP 编码、线程及运行时会额外占用内存。阶段结束释放缓存。只按轨迹拆分批次。

## 已有 Fast 训练集的专家标注

适用于已发布 Fast 且有候选签收索引的 Pick 数据。生产根目录用于保管运行记录。现有 Fast、历史工单和已验收证据保持只读。对比时选不同的正式轨迹，首两批按操作臂和步数一一配对。请先确认授权范围，计划只针对选中的批次，不自动提升并发。

```bash
./r2s.sh inference freeze "$RUN" --fast "$FAST_RELEASE" --previous "$PRIOR_JOBS" --accepted "$ACCEPTED" --batch-size 20
./r2s.sh inference verify-prior "$RUN"
./r2s.sh inference batch "$RUN" 0 --workers 4
./r2s.sh inference plan "$RUN/b000" --parallel 32
# Mac 完成该批次后，再运行下列离线操作
./r2s.sh inference archive "$RUN" 0
./r2s.sh inference inventory "$RUN"
```

- FAST_RELEASE 含 episodes.jsonl、summary.json 和 sft/base/train.jsonl。PRIOR_JOBS 按 g*/工单/binding.json 扫描，ACCEPTED 按实体 ID 查签收文件。通过任务、动作、图像和独立整轨复核的两版历史记录才可复用。首次处理历史库用 verify-prior 重建旧 ID 和指令并与 Fast 逐条比较。发现冲突停止处理。
- campaign.json 冻结主体 ID、旧记录和排期。新队列把清单 ID 写入封存索引，只用其绑定导出路径。受审文本不含内部 ID。单独保留早先未完成或已拒收的工单，排在末批重新标注。新批次失败不自动重复触发整轨请求。根据 receipts 和 transport.jsonl 复核后只补未确认请求。只有这个客户端实例的请求预算随其执行扣减。
- 新标注的数值检查只在历史语义明确且符合前后实测值、臂、方向、坐标轴及单位时豁免重复值。仍拒绝把当前动作的具体数值写进标签。历史评分按各自封存的规则复验。目标和标注模板保持不变。
- archive 先进行完整封存复核，逐轨对齐 Fast 原文、动作、三机图及两种监督，保留拒收记录。只压缩本次生成的可再生输入与审阅图像缓存，校验每个文件后再释放松散副本。原轨迹、图片、验收、回执、标签和时序记录都保留。需要重新核验时先执行 `./r2s.sh inference restore "$RUN" 0`，再使用 verify 和 archive。
- inventory 按已复核旧记录、已归档新记录、暂缓和未归档分别计数。清单用于生产追踪，训练发布另走 labels 流程，包括 SuperManip 原生加载及上下文上限校验。不得用未验收批次或压测数据生成训练记录。

## 仿真 Teacher

仅用于用户明确授权的仿真操作。按[运动流程](motion.md)在服务器上启动受支持的 GPT 轨迹，指定独立的 teacher-port 和足够的反馈等待时间。用新目录运行客户端，每个会话只绑定一个回环端口。

```bash
/usr/bin/python3 -I -B client/run.py \
  --host "$SSH_ALIAS" --repo "$REMOTE_REPO" --teacher-port "$PORT" \
  --teacher-output "$NEW_REMOTE_LOG" --limit 30 --provider tokenlink \
  --model gpt-6.3-astra --effort low --prompt --max-requests 30 \
  --stop "$PRIVATE_DIR/STOP" --allow-live
```

按轮通过 /observe 读取公开历史与当前三机观测，返回可见的决策说明和完整双臂动作后，服务器校验格式并向 /step 提交一次。核对回传的新观察和轮号，再进行下一步。断线时先检查实际 cursor，不能盲目重发动作。结束信号仅表示交互结束，任务成功仍需原有物理验证和独立重放。在线记录保留原始决策，不进入专家重标流程。
