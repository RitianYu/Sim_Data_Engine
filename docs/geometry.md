# Pick 基准几何质检

用于冻结场景入库后的只读检查。每次生成独立的扫描记录和复核包，保留 catalog、USD、物理参数、抓取清单及历史轨迹原样。仅适用已发布的米制、Z 向上、水平支撑、三角网格、盒体及直立局部圆柱碰撞体和 X5 指模。遇到不支持的输入、未完成批次或过期记录时停止出报告。

## 执行

在仓库内使用已配置的 Luminis / Isaac Sim 5.1 离线 USD 运行时。扫描使用 CPU，报告使用 sim-real2sim，均通过仓库入口启动。依赖 OpenUSD、NumPy、SciPy、Trimesh、Embree、hpp-fcl、Shapely 和 Pillow。扫描清单记录实际版本。先运行环境检查，再执行下面两步。

```bash
./r2s.sh agent doctor
mkdir -p exp_output
work=$(mktemp -d "$PWD/exp_output/geometry-XXXXXXXX") || exit 1
./r2s.sh diagnose geometry \
  --jobs 10 --output "$work/audit"
./r2s.sh diagnose geometry-report "$work/audit" --output "$work/report"
```

可重复传入 `--scene S011` 等 ID，仅扫描指定场景。两个输出目录须全新、独立且位于资产库之外。场景 ID 以集合清单为准，并不连续。原始扫描保留 scan.json、progress.json、status.json、records 和失败时的 failed。报表生成再次校验目录、对象和候选清单、文件大小和修改时间、各夹指数据与汇总分档。TSV 使用清单已有的 SHA-256，其他输入的元数据核验无法检测刻意保持大小及时间不变的改写。

解压 review.zip 后双击 index.html，或直接打开 report/public/index.html。在场景列表筛选，选择物体，查看头部初始帧、剖面和数值。黄框仅包围头部相机实例掩码可见部分。页面完全离线。截面沿闭合轴，截取离中心面 0.017 mm 的切片，优先选存档抓姿中偏差最大的一项。截面经简化并局部裁切，三维最近点可位于切片以外。

## 测量

1. 从实际组合后的 scene/ready.usdc 读取可见网格、碰撞几何和 X5 link7/8。应用 settle/raw.npz 末帧刚体变换。以指关节读数消除开度，从 link6 推回指模零位，核对视觉与碰撞源三角网格。对两指独立从 44 mm 向内寻找首次碰撞接触。正值为此刻完整可见网格间最近距离。负值为发生相交时沿开指方向退至分离的位移，不能解释成法线穿透深度。每个姿态取两指绝对值较大者，候选物取各已记录手臂的最差值。名义姿态基于 pick_inventory 的抓取中心、接近方向和偏航角。静态距离搜索在非凸、多次进出或完全包含的情况下可能漏检。
2. 另对所有物体的可定义顶抓区探测，圆柱允许时尝试六个角度。这一组不保证可达，不与存档抓姿相加。六向各 33 × 33 射线比较外观与碰撞体外壳的首次命中，报告共有射线深度残差和轮廓失配比例，避免把瓶颈、把手等非夹持区域直接当作接触失败。
3. 在物体底面用 31 × 31 网格及最低点附近顶点检查局部落座。在距标称板面 25 mm 高处向下发射，配对限定在上下 30 mm。穿入用第五低的差值抑制孤点，悬空看最小间隙。超过 ±1 mm 加 0.001 mm 容差触发复核。无效顶点影响的三角形只在内存跳过，记录坏顶点和被跳过的面。外观任一轴超出碰撞包围盒大于 100 mm 且大于该轴尺寸时，标成极端离群。两种情况都将落座置为未知，不能凭剩余可测表面放行。
4. 水平支撑面按不超过 15 mm 间距向下采样，只测未被其他碰撞部件挡住的部分。环境可见面在标称高度 ±30 mm 内才配对。固定框架每面用 5 × 5 射线，从外侧 15 mm 内射 45 mm。槽、倒角、重叠结构和装饰均可形成差异。框架仅作定位，不用于场景判废。每对动态物体先比世界包围盒，有重叠才测三角面距离，未覆盖完整包裹和运动碰撞。
5. 距离单位为 mm，角度单位为度。按四位小数记录。A ≤0.5，B 为 (0.5, 1]，C 为 (1, 3]，D ＞3，U 为无有效测量。这些阈值用于复查排序。网格指纹按 0.001 mm 量化顶点及有序面生成，不区分纹理，剔除坏面后才计算，不能当作语义资产 ID。

## 统计与取舍

- 物体主风险 primary 取已入选物体的存档抓姿超限或未知、所有动态物体的底部异常或未知、自身网格缺陷的并集。同一物体和同场景按 ID 去重。未入选物体的存档抓姿记 U，单独的 U 不计入主风险。场景出现一个风险物体仍可保有其他可选目标。
- 初筛 shortlist 要求有至少一侧存档抓姿的两指均 ≤1 mm、自身落座正常且没有已知网格缺陷。每行一个物体和手臂组合。进一步限制 context_review 为 False 可排除环境网格异常、指模不符、动态表面相交、目标支撑面未测、绝对差 P95 ＞1 mm 或未配对超过暴露样本 5% 的情形。支撑面疑点与实际物体落座分开记录。
- summary.json 给出总计与分批数据。scenes.csv 按场景列出风险和剩余初筛数，objects.csv 按 scene + object 列出落座、指纹、外壳、候选和抓姿。contacts.csv 中 left / right 为存档抓姿，geometry 为额外探针。panels.csv、frames.csv、fingers.csv、defects.csv、pairs.csv 分别对应支撑面、固定结构、夹指源网格、异常明细和进入精检的物体对。无行的表省略。
- 结论仅覆盖已发布几何和静置姿态。此检查不运行 cuRobo、不求精确执行后的手指变形或 PhysX 烹制碰撞体、不验证摩擦、质量、时序、腕部图像、夹持稳定性或 SFT 可用性。下游需按实际新抓姿复核，独立执行 PhysX 抓取、抬升、保持与三机观察。不得将初筛率作为抓取成功率或直接改变原库准入状态。

## 分层拟合与独立修订

`geometry-repair --method radial` 从 几何检查的单场景的原记录读取实例名，只适用于已稳定落座、原为单个盒或圆柱碰撞体、局部 Z 轴直立、截面接近圆形的独立刚体。每次单独处理一个目标。输出的 scene/ready.usdc 是引用原场景的强层，只禁用该实例原碰撞体并添加新形状。需要原库路径可读。保留相机、驱动、支撑、外观、原始材料、质量、惯量和重心。惯量和重心仍为原先估计值。单独输出物理描述、revision.json 及 geometry.json，重新打开 USD 检查几何变换，比较指模、视觉与非目标碰撞体。禁止将诊断目录作为签收版发布。

各高度从外向内发 96 条射线，纵向步距不超过 0.32 mm。拟合可偏心的圆截面并按半径和中心变化合并，使用相邻区间合并过薄层。默认拟合公差 0.42 mm，超过 40 层时逐次放宽至最多 1 mm 并记录实际取值。公差用于合并，实际夹持误差由独立几何测量给出。横截面偏离圆形过大或不连续、网格异常、无可用抓姿时拒绝。细小离轴凸起和中空部分可能被简化，不能用于依赖开口、杯耳、内壁、薄片或复杂非凸几何的任务。原抓取清单及静置数据仅作为配对参照，不为新几何分配可达性或验收状态。

## 同动作物理与视觉复核

使用标准 cuRobo 工单下已独立重放的某个批次，保留 run 和 replay。示例中的 PAIR 指向二者的共同父目录，RECORD 指向上一步 audit/records 的单场景 JSON。按实际空闲卡选择 GPU。各输出必须是新目录。

```bash
: "${PAIR:?path to verified cuRobo batch item}" "${RECORD:?path to scene record}" "${TARGET:?instance ID}"
mkdir -p exp_output || exit 1
work=$(mktemp -d "$PWD/exp_output/geometry-trial-XXXXXXXX") || exit 1
./r2s.sh motion verify "$PAIR/run" --replay "$PAIR/replay"
./r2s.sh diagnose geometry-repair "$RECORD" --target "$TARGET" --output "$work/revision"
./r2s.sh diagnose geometry-trial "$PAIR" "$work/revision" --gpu 0 --output "$work/trial"
./r2s.sh diagnose geometry-trial "$PAIR" "$work/revision" --gpu 1 --output "$work/repeat"
./r2s.sh diagnose geometry-contact "$work/trial" "$work/repeat" --output "$work/contact"
./r2s.sh diagnose geometry-render "$work/trial" --gpu 0 --output "$work/frames"
./r2s.sh diagnose geometry-compare --pair "$work/contact" "$work/frames" --output "$work/report"
```

每次 PhysX 从原始初态静置 1,500 步。若新的底部代理导致且仅导致目标平移偏差任一轴超过 2 mm，在动作前中止。用下方命令按失败记录重试，然后用新修订和新的输出目录重跑后续步骤。只允许在首个方案底层有足够高度时增加内接方形接触底座，保持总高度。其他情况保留失败证据，禁止放宽初态阈值或重置物体。

```bash
./r2s.sh diagnose geometry-repair "$RECORD" --target "$TARGET" \
  --retry-settle "$work/trial" --output "$work/revision-retry"
```

- 动作来自原 run，核对每一项与原控制命令及原重放一致。每个场景的两版使用相同宏动作，控制器根据实时状态闭环执行。允许动作耗时不同，禁止焊接和控制载荷。额外两次修订版仿真要求记录完全相同的状态、控制和接触。诊断失败不覆盖原结果。
- 对照采用原版 replay 和新轨迹。沿用任务标准，包括抬升至少 55 mm、支撑脱离、邻物检查、末尾 0.5 秒保持等。分别在动作后 1 秒和 5 秒判定。额外要求从闭合完成到末帧每个 250 Hz 物理采样点的双指绝对偏差都不大于 1 mm，且后滚 5 秒双指实际接触比例至少 90%。用真实姿态变换原装指模与目标可见网格，穿入仍按开指方向测量。整轨接触通过不代表每个动作到位，检查 stopped 计数和速度、滑移后再决定是否生成训练数据。
- 对照图来自原版重放与修订版实测姿态，在相同可见 USD 场景中以 640 × 480、16 spp 重新渲染三机。每个动作结束时刻与额外保持 0.5、1、5 秒配对。主动腕视图检查物体轮廓、指尖留空、遮挡与滑移。图像本身不能测量三维接触。报告校验每张图对应的状态、时刻和相机误差。`--pair` 可重复传入。解压 review.zip 打开 index.html，保留原始图和数值 CSV 供核对。

## 多形状碰撞体自动修订

继续使用上面的对照命令。默认 `geometry-repair --method auto`，也可以指定 `--method radial` 单独复测旧的圆截面算法。每次输出到新的诊断目录。原库须可读，输出不能位于原库或资产根目录。只接受已有静置与抓姿记录、落座正常、无已知网格缺陷、物理定义未共享且原代理为一个盒或圆柱的目标。保留其他物体、外观、支撑、机器人、相机和物理参数。改形状不会重新估计惯量、材料或重心。

### 如何选择形状

1. 依据局部网格几何生成候选。除圆截面拟合外，支持整体凸包、连通部件、主轴及坐标轴分片。用竖直射线寻找中心孔或深凹。疑似开口加入扇区分解。普通候选缺少合格的存档抓姿，或疑似开口的遮挡比例仍高于 5% 时，增加正交网格或分层扇区。每个凸件最多 60 个顶点，每套最多 48 件。凸件使用 USD Mesh 与 PhysX convexHull。
2. 对每套候选测量存档双指接触、六向射线外形残差 P95、轮廓漏配、支撑高度、中央射线遮挡及件数。按 `geometry/auto.py` 的加权代价选一套，写入 `revision.json` 和 `geometry.json`。选型不读取抓取结果。存档抓姿参与选型，因此同一抓姿的静态改善不能独立证明修复成功。开口检测是启发式，薄壳、把手、内壁和偏心孔仍可能被填平。不能将名义姿态的误差直接用于其他姿态。
3. 未测得双侧接触时保留空值。即使所有候选都没达到 1 mm，仍可输出最佳诊断层，不能凭命令成功即放行。重开叠加后的 USD，核对目标和指模网格、其他物体碰撞几何及来源。以原起点重新静置并执行 接触复核 的双重重放。
4. 仅在首次试验未下发动作、完成 1500 步静置且只有目标超过 2 mm 位移阈值时，可传入 `--retry-settle "$work/trial"` 另建新修订目录。仅允许与初次几何完全匹配的方案。对单独承重的凸件，沿局部最低处裁掉 1.5 mm，在距底面 0.85 mm 处截面内取保守矩形做平底，保持原支撑高度。底部多件共面、过窄或偏心时拒绝。圆截面算法仍沿用其专用底面规则。复验沿用同一静置门限，保留失败记录。

### 配对原则和读数

- 用原版生成 cuRobo 动作。Pick 工单可以在预检时指定 `inventory_pose: true`，同时给出 arm、region 和 strategy，采用清单中匹配的世界抓姿转到 Base，斜向接近时原路抬升。或用 `jaw_yaw_deg` 指定直立圆柱的 Base 夹指开合方向。两个选项互斥。对照两侧必须重放同一串动作，不按修订后表现换目标、换抓姿或重新规划。
- `geometry-compare` 可以多次传入 `--pair`。离线包内的 `metrics.csv` 每例两行。static 仅在所有存档臂均可测时显示最差值。physical 与 extended 表示动作结束后 1 和 5 秒的任务判定。peak 包含闭合结束后到 5 秒末帧的全部时刻，掉落会使距离变大。both_peak 仅包含 PhysX 报告真实双指同时接触的采样点，没有这样的采样点就留空。rate 是后滚 5 秒的双指接触比例。gate 是 接触复核 的整轨判据，独立于 static。浏览器可按场景 ID 切换对照，在同一宏动作时刻查看两版相机和接触数据。
- 除实际夹持区域，还需检查底面、非目标结构和完整外形。重点复查无静态抓姿、控制器提前停下、接触中断、抓取通过但网格偏差超限的例子。腕部遮挡时配合头部视角和逐步 CSV 判断。自动诊断不签发场景，不写回源资产，也不导出 SFT。

## 在修订资产上重新规划

本流程以已完成 多形状诊断配对的修订层为只读输入，保留原目标、操作臂、可见场景、初态和控制器。支持几何重选、cuRobo 重新求解、逐步 PhysX 操作、独立重放和同阶段相机对照。仅作诊断，不签发 SFT 或发布资产。

```bash
: "${OLD:?paired repair trial directory}" "${CONTACT:?previous geometry-contact output}" "${FRAMES:?previous geometry-render output}"
mkdir -p exp_output || exit 1
work=$(mktemp -d "$PWD/exp_output/replan-XXXXXXXX") || exit 1
./r2s.sh diagnose geometry-grasps "$OLD" --output "$work/set"
./r2s.sh diagnose geometry-replan "$work/set/candidates.json" --rank 0 --gpu 0 --output "$work/trial"
./r2s.sh diagnose geometry-audit "$work/trial" --output "$work/initial"
./r2s.sh diagnose geometry-repeat "$work/trial" --gpu 1 --output "$work/replay"
./r2s.sh diagnose geometry-audit "$work/trial" --repeat "$work/replay" --output "$work/verified"
./r2s.sh diagnose geometry-views "$work/trial" --gpu 0 --output "$work/frames"
./r2s.sh diagnose geometry-replan-compare --pair "$CONTACT" "$FRAMES" "$work/verified" "$work/frames" --output "$work/review"
```

- `OLD` 指向固定旧动作在修订层上的实际试验目录。只借用已验证来源、原抓姿作为搜索起点和操作前的静置状态，不复用旧的关节路径或控制命令。左、右对照共用同一份 USD 修订层。检查两次静置的每个采样点。不要将修订前的原版轨迹当作左侧对照。
- `geometry-grasps` 默认搜索附近高度、偏航和沿垂直于夹爪开合方向的水平偏移。可用 `--seeds FILE` 输入非空 JSON 列表，每行依次是相对偏航角（度）、高度变化（mm）、横向偏移（mm）、绝对倾角（度）、接近距离（mm）、是否竖直抬升（1 竖直，0 沿接近路径退回），可选第七项沿开合轴的偏移（mm）。偏移在 Base 系旋转到新偏航角后应用。根据两指首次接触开度微调中心。按初始列表优先级和两指接触误差排序。检查开度、静态指面误差和从初态起连续的局部 IK。没有候选时查看 rejected，另建候选集。静态筛选不保证接近路径无碰撞。
- `--rank` 为 ranked 中的零起始序号。保留 planning.json、IK + PRM 关节路径、宏动作与实测状态。从实际 link6 位姿、当前开度计算每个 Base 增量动作。沿用原有 PhysX 验收和 接触复核 整轨判据。未经重复验证的 assessment 只能作为下一次试验的依据。失败时保存目录，换抓姿、接近距离或抬升方向重试，固定最大尝试数，禁止改物理参数、阈值或用旧轨迹替代本轮结果。
- `geometry-replan-compare` 允许多个 `--pair`。每对须已独立重放并通过状态和接触事件等价检查。按闭合前、闭合、抬升完成、保持 0.5、1 和 5 秒对齐真实帧。宏步数不等时短序列可重复显示同一帧，不插值图像。离线包保存三机图、位姿与动作对照、旧新接触 CSV 和新规划的关节路径。
- 统计首次实测、所有尝试、每个目标首条联合通过的结果。手工设置或结合失败反馈修改搜索范围时必须披露。relative_mm 与 relative_deg 分别为闭合完成后物体原点在活动臂 link6 坐标系内的最大位移与最大相对转角。可检测物体在指间转动或滑动，独立于联合判据。遮挡、转动或控制器提前停止需单列，避免将通过实验直接解释成可训练。
