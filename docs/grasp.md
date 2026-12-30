# 从已验收场景生成抓放轨迹

当前实现先由 Codex 理解需求并写工单。工具验证已通过的 scene，按物体局部区域生成候选，执行 cuRobo 规划、物理操作、独立重放和筛选。当前只支持 RoboDojo 固定基座 X5、独立支架、单次由一臂操作、另一臂保持和三路第一人称观测。默认不接入外部模型。

## 新会话入口

先读 OWNER.md。用户给出已有 scene 时，无需重新建模。新增场景必须先完成 scene 工单和视觉签收，再建立轨迹工单。用户指定 GPT 自主规划时，改读 r2s-teacher，走原有的隔离策略接口。不得自动替换为专家规划。

```bash
# 在当前检出的仓库根目录执行
./r2s.sh agent route adapt trajectory --planner curobo
./r2s.sh agent plan examples/trajectory.json
mkdir -p exp_output
base=$(mktemp -d "$PWD/exp_output/operation-XXXXXXXX") || exit 1
./r2s.sh agent build examples/trajectory.json --gpus 0 1 4 7 --output "$base/order"
./r2s.sh agent status "$base/order"
./r2s.sh agent verify "$base/order"
```

新工单选中候选后自动按[三路轨迹渲染](trajectory-rendering.md)生成 `order/rgb`。默认使用 Blender，可在 build 命令追加 `--renderer isaac`。按 `agent verify` 的整单结果交付。仅查看 `batch` 的通过数无法确认画面齐全。

先检查 GPU 占用。每一对依次为物理与渲染 GPU，只有一对时串行运行。原始命令和环境记录需保留在新目录。外层监控读取 status.json、history.jsonl、batch/vNN/status.json、run.log、replay.log 和 verify.log。进程失败时读最早的异常。避免在同一目录重试。

[示例工单](../examples/trajectory.json) 中的 scene 可使用 `library:pick100_S011`、工单相对路径或绝对路径。示例取 `feed` 已验证的右臂局部抓姿，`stored_grasp: 0` 仅配合候选 0 使用。新布局需重新规划和实测。见[正式库](library.md)。prompt 记录原始需求，规划器根据 operation 执行，CLI 不自行推断自然语言。count 为需要的轨迹数，variants 是可复现的候选编号，缺省时从 0 开始分配，要求多条时额外尝试一个。limit 默认上限 21 步。每张工单执行一种抓取策略。切换策略时使用新工单，需合并比较时分配不同编号，保留相同初态、任务和预算。

用 `operation.arm` 选择 `left`（默认）或 `right`。先检查该侧的可达性，失败时保留诊断，不静默换臂。每张工单固定一侧。规划、夹爪开合、双指接触、TCP 回放和路径比较都绑定选中的手臂。三机和双臂状态始终完整保留。可用 `object_name` 给出可观察的英文目标名称，工单的 `target` 仍须匹配实例名。

对同类多实例，先在初始三机画面用可见特征、所在层或相邻参照物限定目标。只给复核者英文指令和初始视图，让其独立定位。如果存在第二个合理候选，即使选中了目标也要改写并复核。`pick` 可指定 `operation.hold_seconds` 为 `0.5`，将现有验收窗口显式写进英文指令。当前仅支持该时长，省略时沿用原措辞。保持由物理后滚完成，不增加等待决策。

```json
{"kind":"pick","arm":"right","target":"coupler","object_name":"pneumatic coupler"}
```

Pick 从真实初始开度开始。需要张开时保留一次正开度动作，下降后独立执行闭合。最后抬升完成后不向策略追加等待，保持最后的控制目标再模拟 250 个物理步，检查末尾持续夹持和稳定性。在线和独立重放使用同一段检查窗口。重放后续延长的诊断不产生监督。详见[动作协议](protocol.md)。

| 任务 | operation 必填项 | 成功依据 |
|---|---|---|
| pick | kind、target | 双指实际夹持，目标脱离支撑并稳定保持 |
| place_in | kind、target、destination | 夹持搬运，开爪后目标在容器内稳定受支撑，机械臂回位 |
| place_on | kind、target、destination 为 table、xy_base_m | 在指定桌面位置释放，保持稳定接触，机械臂回位 |

表面落点使用 Base 下的米制 XY，须来自任务目标。承接面的高度取自场景中的桌板。容器需要 scene_spec 中的内腔。物体从碗或笔筒取出时给出 source，避免将桌面当作原支撑。target、source 和 destination 都是场景实例 ID。额外支持 region、strategy、offset_m，后者作用于球面高度或圆柱轴向。夹爪开度上限 88 mm，预检每侧预留 2 mm。使用 oblique 时夹爪倾斜约 12.6°。side 为受约束的水平接近候选，目前仅允许无遮挡的 pick，尚无本轮成功实测。不得将预检结果直接交付为轨迹。

对于净空有限的层架，可在独立放置物体的 pick 中显式选择抓取高度和提起距离。参数均为米，省略时保留原路径。不得与 `source`、`stored_grasp` 同时使用。使用 `inventory_pose` 时，仅允许在独立物体的侧抓（`side`）中指定 `pick_lift_m`，沿用已登记的接近方向和接触中心，禁止叠加抓取偏移。

- 独立物体的盒形抓取区域可用 `jaw_yaw_deg` 在俯抓时调换两指朝向。仅允许直达路径，角度须与抓取轴相同或相差 180°，夹持中心和开口宽度不变。直立圆柱沿用原来的偏航规则。
- `box_z_m` 沿单个直立长方体碰撞体的局部 Z 轴调整接触中心，范围为 −0.040 至 +0.040，偏移后距端面须至少 0.012。不可同时使用 offset_m 或 jaw_yaw_deg。
- 面向世界负 Y 方向开口的层架可为反向倾斜的纸盒抓取指定 `box_shelf_entry_m`（0.08–0.18 米）及可选的 `box_shelf_rise_m`（0–0.04 米）。先回撤再向下层对齐，夹取后先抬高 42 毫米，向外移动 80 毫米并完成 70–100 毫米的总抬升。仍需独立回放并检查邻物碰撞。
- `box_tilt_deg` 仅与 box_z_m、oblique 和直达路径配合使用，可在 20° 至 55° 间指定夹爪偏离垂直方向的角度，用于避开上层隔板。若原接近方向被挡，显式设置布尔值 `box_opposite: true` 可保持夹持面不变，从相反方向倾斜接近。只对显式指定倾角的长方体生效，仍需通过同样的 IK、完整执行、重放与接触验收。
- 当上方有层板且已登记水平侧抓时，可在显式指定 `pick_lift_m` 的同时使用 `shelf_exit_m`（0.010 至 0.160）。闭爪后沿原接近路径反向退出，同时抬高 0.024 m，再在该水平位置达到最终提起高度。如需跨过层板前沿，可显式给出 `shelf_clearance_m`（0.010 至 0.050），先垂直提起该距离，再水平退出，最后在层板外继续提升。该位移只控制机器人目标，物体仍由接触驱动。须另验上方、侧向净空和延长保持。
- `pick_lift_m` 只适用于直达路径（variant 0），范围为 0.065 至 0.135。终点还须高于支撑面至少 0.055。该值描述规划的提起距离，实际物体升高、稳定保持、接触与独立重放仍须逐项验收。

```json
{"kind":"place_in","target":"pear","source":"fruit_bowl","destination":"empty_bowl","region":"belly","offset_m":0.003}
```

```json
{"kind":"place_on","target":"cola","destination":"table","xy_base_m":[0.380,0.406]}
```

```json
{"kind":"pick","target":"blue_mug","region":"handle-y","strategy":"top"}
```

## 资产与操作的分离

- `grasp/affordance.py` 从当前物理碰撞体派生局部区域。球、圆柱、盒及带手柄的组合体按形状处理。元数据保留资产 ID、版本、碰撞体、局部中心、夹持宽度和朝向。圆柱根据实际轴线处理直立或横放。可见但缺少碰撞体的部位不作为独立接触面。
- `motion candidates` 与 `motion run`、`motion diversify` 一样可以直接使用 `library:ID` 或已验收目录。该预检命令支持将版本化的 affordance.json 入库。在库中存在同名同版本且完全相同的记录时复用，有冲突则拒绝。operation 可以内联该 profile，或由当前场景重新派生，均会检查与场景碰撞体的一致性。当前未接入学习式抓取模型。
- `grasp/planning.py` 统一检查初态、夹爪净空、支撑面、相邻球形碰撞体与局部 IK。预检只覆盖部分碰撞情况。cuRobo 使用桌面与停放手腕的碰撞近似，接触和任务完成以实际 PhysX 为准。`grasp/paths.py` 负责共用的 X5 位姿变换、路径参数和规划输入。旧的苹果换碗记录仍按其原任务语义重验。
- `tasks/trace.py` 统一读取连续测量和延长观测。通用验收在 `tasks/acceptance.py`，不接受仅靠夹爪命令或几何距离推断成功。双指接触、抬升至少 55 mm、目标底部越过容器口或支撑面至少 10 mm。pick 要求末尾 0.5 s 持续夹持。放置要求夹持中向目标推进至少 50 mm，开爪、稳定支撑至少 0.5 s，支撑覆盖率至少 90%，速度小于 20 mm/s。place_on 目标半径为 45 mm。检查容器姿态、同容器其余物体和放置回位。
- `harness/trajectory.py` 发布前重算候选和实际执行证据。重复原动作能够复现失败，只有 task_verified 才是成功。数目不足返回 shortfall，保留部分结果。用 [motion compare](diversity.md) 汇总同一任务的多个批次，禁止将不同目标混在一起。pick 没有跨容器搬运段，仅按夹爪角度与接近路径判重。这仍是偏航和路径判重，未单独奖励抓取中心或倾斜角变化。
- 交付清单为 trajectory.json，完整证据为 selection.json 和每条 run、replay。sft_eligible 保持 false。单独请求 dataset 时才进入 r2s-annotate 与 r2s-dataset。提示只暴露允许的任务说明，避免沿用错误的苹果任务。工具预留的外部模型仍禁用。
