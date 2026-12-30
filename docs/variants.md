# 批量场景增广

先用 `agent route batch scene` 获取操作规范。锁定本体和来源版本，明确支架与头相机是否需要在变体之间重新安装，定义可变布局、支撑面、物体替换范围、预期数量与去重规则。每个变体单独保存完整的改动清单与父级身份。

1. 从 `agent scenes` 选定库中场景，或使用已签收输出的绝对路径。用 `agent verify` 复验父场景。改动支撑面时重新检查面板、台阶、跨缝、倾覆和支架间隙。
2. 每个变体使用一张 `adapt` 工单。先 `agent plan`，再按[手册](harness.md)执行、看图、签收和复验。批量静态筛选可使用 `library support-scenes`，其产物须另行通过工单签收才可用于操作。
3. 分别记录候选数、静态拒收、审图拒收和通过数。不能要求旧轨迹在新布局上成功。需要动作时对每个变体重新规划与独立回放。

桌装配方产生的 collection.json 仅用于该配方的静置结果。各类关节或静态探针都不得当作训练动作。

## Pick 基准的多维变体

`agent augment` 面向已验收、带 fixture 的 Pick 库场景。它复用布景、原版双臂和各物体的物理资产，逐件生成独立的 adapt 工单。目标停在 scene，未指定抓取目标。普通 adapt 不带 variation 时维持默认安装。

```bash
source env.sh
./r2s.sh agent route batch scene
./r2s.sh agent verify library:pick100_S001 --baseline
./r2s.sh agent augment library:pick100_S001 --count 10 --seed 54 --output exp_output/fruit-plan
./r2s.sh agent plan exp_output/fruit-plan/v000/intent.json
./r2s.sh agent build exp_output/fruit-plan/v000/intent.json --gpu 0 --output exp_output/fruit-plan/v000/scene_run
```

需要直接批量构建时，换一个全新输出目录，在 augment 后追加 `--gpus 0 1`，每卡一个串行队列。用实际分配的 GPU 编号。输出含 plan.json、每例 intent.json、scene_run 和 result.json，构建完成后汇总 results.json。有失败会返回非零，保留其余工单。排查物理错误、相机遮挡和设备故障，再用新目录单独重跑。重试不覆盖原工单。

- 位置与状态。poses 以米和弧度表示各物体的世界 x、y 和绕竖直轴的角度。允许在原层板内散放、分排、偏置、斜向排布或分成两组。包围盒、间距、隔板、上方净空和真实接触需要联合检查。循环采样偏好并非布局类别的验收证明。按同名物体比较平面位置与状态，汇报最近邻间距。生成器会拒绝同批精确重复的摆放。
- 容器与堆放。默认不引入额外承托。用 `--relations schedule.json` 按工单顺序给出等长数组。每个父物体仅放一件，同层、不嵌套。inside 支持带有已验证内腔的 tray，stack 需要单个平顶箱体碰撞形状。载物中心和底部高度从碰撞形状计算，复核持续支撑、容器边界、相对滑动、额外接触。先检查基准 request.json 的实例名称和形状。
- 曲面支撑。可用 `--disks disks.json` 为指定层板附加圆形边界，取原面板与圆盘交集。格式如 `{"lower":[0,0.21,0.555]}`，数值为世界圆心和半径，单位米。检查转向后全部四角并留 2 mm 余量。需根据实际可见面设置，矩形碰撞体本身无法说明弧形边缘。其他不规则边界需要另行审图。
- 机器人。joint_delta 为左右各六关节的初始偏移 rad，finger_m 为左右单指行程 m。mount 为落地架绕平面锚点 (0, −0.45) 的 x、y 平移 m 和偏航角度数。stand_height_m 单独设置安装板高度。独立支架留出至少 10 mm 间隙，安装后刚性锁定。两臂间距、腕相机挂接、内参及原装外观保持不变。
- 镜头与光照。head_m 在基座系平移头相机，head_deg 在相机局部系绕 xyz 旋转，单位度。每例写入独立标定，实测帧与三机投影须一致。检查头部外壳是否进入镜头。light 控制日光、补光、环境光倍率、RGB、日光角直径和方位偏移。明暗与阴影以渲染原图判断。
- 验收。250 Hz 静置 1,500 步，检查漂移、末段接触、双臂驱动、FK、相机和至少一个可见静态候选。不要沿用基准的近景检查姿态。可在独立布置的 adapt 工单内写入针对当前安装方式重新选取的 inspection_poses，近景必须覆盖操作物及支撑。用当前初态的三路原图、全景和俯视独立审图，按[签收流程](harness.md)填写 critique，再运行 agent review 和 agent verify。没有照片对照的适配件不能据此升级为新基准。

例如仅在第二个变体把猕猴桃放进盘子，先确认该基准具备相应承托关系。

```bash
mkdir -p exp_output
printf '%s\n' '[{},{"kiwi":{"kind":"inside","parent":"dish"}}]' > exp_output/fruit-pair.json
./r2s.sh agent augment library:pick100_S001 --count 2 --seed 54 --relations exp_output/fruit-pair.json --output exp_output/fruit-pair --gpus 0
```

对已签收实例运行 `./r2s.sh agent occlusion exp_output/fruit-plan/v000/scene_run`。同级生成 scene_run.occlusion.json。离线投影静置末帧的各物体可见网格，与头相机实例分割相交。画内独立投影至少 100 像素，被其他操作物体或双臂分别覆盖至少 30 像素且达到 15% 时标记对应遮挡。这个估计忽略家具、自遮挡和画外部分。不能仅按可见像素不足推断被其他物体挡住。

## 布局与碰撞体

从已验收的场景调整物体位姿时，先复核父场景签收记录，再按实例对应的资产读取质量、惯量、接触材质和完整碰撞体。位置或朝向变化不应改变物体局部几何。替换支撑面时另建支撑面碰撞体。更换物体本身需按新物体重新制作和验证。

对分段凸体按完整物体宽度筛选夹爪可达性，不能把底部薄片当作抓取区。静态候选只表示可继续规划。新布局需要独立执行、接触检查和重放后才能用于训练。

对已在带倾角的稳定姿态下验收的物体，使用同一支撑层的 Pick 场景 `adapt` 请求时，可以在顶层传入 `resting_objects` 实例名列表。只支持无堆叠、无容器关系的直接支撑布局。对列出的实例，继承父场景签收的高度和完整朝向，平移至新平面坐标，再绕世界竖直轴应用请求偏航角相对父场景配方的差值。狭槽和托架仍需通过静置、支撑接触和可达性检查。
