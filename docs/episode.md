# 双臂测量与配方样本

原生场景使用 [控制协议](protocol.md) 和 [发布手册](labels.md)。以下为桌装配方的测量契约，频率与目录不得混用。

[三类轨迹处理](protocol.md#按决策来源选择转换路径)区分真机高频数据、专家路径与 GPT 决策。GPT 一次提交对应一个决策标签。不得从高频执行反推或合并 GPT 标签。

视觉设计单独使用 [preview 与视觉验收](visual.md)。`visual_accepted` 只表示当前设计图已审查。下文的物理和发布条件适用于完整操作样本。

批量场景使用 [批量处理约定](variants.md)，每条静置记录只用于验收，不能标记为抓放轨迹。

以 episode 目录为完整单位。只有存在 manifest.json 且 status 为 PASS 的目录可以提供给训练端。消费前运行 `./r2s.sh recipe verify <目录>`。本机界面、图像和视频均通过该目录关联。reference 目录仅作视觉回归参考。

| 相对路径 | 内容 |
| --- | --- |
| request.json、scene_spec.json | 原请求、证据路径、实际使用的任务、布局与假设 |
| scene/assets.json | 按 asset_id 定义的类别、版本、来源、物理精度和视觉几何参数 |
| scene/physics_spec.json | 分离的刚体、碰撞体、材质、质量、质心、主惯量和来源 |
| scene/alignment.json | 动态物体视觉与碰撞局部包围盒差值、容许值、碰撞体数量 |
| work/visual.json、work/scene.json、work/trajectory.json | 文件摘要，绑定同一次建模、规划和执行。恢复与发布前拒绝上游变化 |
| scene/scene.blend | Blender 源资产和初始相机 |
| scene/scene.xml、initial.npz | 刚体描述与初始关节、物体状态 |
| scene/wood.png、buffers.npz、materials.json | Blender 导出的贴图、网格和材质描述 |
| scene/ready.usdc、scene/settle/validation.json | 已测试的 Isaac Sim 初始场景和独立静置报告，保留同一执行主机纹理路径 |
| scene/visual.usdc | 发布阶段用于路径追踪的纯视觉舞台 |
| plan/commands.npz、waypoints.json | 500 Hz 关节位置目标、专家关键点 |
| physics/physics.usdc | PhysX 初始关节、驱动、材料、质量和碰撞形状 |
| physics/raw.npz、contacts.npz、events.json | 实测运动、接触报告与阶段放行记录 |
| physics/physics_500hz.npz | 全控制频率实测状态，含初态与终态 |
| physics/trajectory_25hz.npz | 与 RGB 逐一对应的实测状态 |
| physics/calibration.json、bodies.json | 相机、末端定义、关节顺序和刚体索引 |
| physics/validation.json | 运动学、接触、任务状态、落点与稳定性 |
| rgb/相机名/0000.png | 独立无损 RGB 原图，每帧 640 × 480 |
| observations.csv | 相机路径、帧号、步号、时间、双臂 EEF 和夹爪开度 |
| render.json | 每段的实际渲染配置、帧序号、相机误差和图像检查值 |
| videos/ | 三路独立预览和三路横向拼接预览 |
| work/、history.jsonl、status.json | 进程日志、监控、阶段历史和最新状态 |

## 桌装配方的文件约定

`schemas/scene.py` 的 Scene 包含 spec、assets、physics。scene_spec.json 的 instances 用实例名作键，保存资产 ID、世界位置 position_m 和四元数 quat_wxyz。任务用 target 和 container 引用实例。几何和物理定义按资产 ID 关联，不能缺少定义、重复关联未知实例或使用不合法的位姿。背景是 L0 视觉几何。桌板是 L1 静态支撑面。动态物体用 L2 和 L3。机器人模型、安装与标定由 robots 模块维护。

- 生成顺序为 recipe.resolve、Scene.save / load、recipe.prepare、Blender model 和 export。Blender 读取同一份几何和初始位姿。scenes/compile.py 将物体物理参数和实例位姿编译给 scene.xml，和 X5 描述合并。它是派生产物，修改应从来源参数重建。
- shape 使用物体局部坐标。size_m 对球体为半径，盒子为三轴半长，圆柱为半径与半高，胶囊为半径及独立 endpoints_m 两端点。质心为局部米，惯量为 kg·m²。静摩擦、动摩擦、恢复系数分开记录。来源字段标明经验估计、几何设计或公式推导。碰撞体与渲染网格允许有明确记录的近似误差。
- 检查世界初态和局部包围盒，容差见 kitchen/recipe.py。果蒂、杯把、香蕉梗等细节不参与抓取。该预检不证明内腔、接触与真实材料一致。当前厨房模板单独进行 1500 步静置测试。客厅另有 [6 秒静置、嵌套支撑、内腔和关节测试](simready.md)。
- scene/ready.usdc 在同一舞台组合物理和视觉，作为完整 Stage 打开，保留原目录木纹路径。文件保存**经过静置测试的初态**。静置后的测量值保存在 scene/settle/raw.npz，接触和结果在同目录。任务从相同初态重新开局，避免将测试静置步混入控制时钟。
- 厨房的 3 秒静置检查初始基座、左右安装点和关节保持。每个被动物体须与桌面接触，禁止额外接触，最大位移小于 20 mm，末 0.2 秒支撑比例至少 90%，峰值线速度小于 0.02 m/s，峰值角速度小于 0.5 rad/s。只对独立摆在桌面上的六个物体有效，堆叠场景必须另定支撑关系。
- 计划和参考引导记录在 plan/waypoints.json，关节目标在 plan/commands.npz。合成示范诊断单列，不计入真机验证。
- 在通过检查的工件上继续执行。改动 request.json、物理配置、导出网格、控制、实测轨迹等会使原检查点失效。摘要保护已保存的文件，不追踪外部 URDF 或代码更新，改变模型或代码后请新建运行。历史回放清单沿用其原始证据验证，不能用于恢复新生产。

## 时序与坐标

- 两个物理安装点之间的中点为 x5_base 原点。X 前、Y 左、Z 上。固定基座不参与运动。左右臂顺序为 left、right。每臂六个旋转关节和两个夹指移动关节。旋转用弧度，长度用米。
- t 为仿真秒，step 为物理步。第 i 个 RGB 观测对应第 20i 步，采样间隔 40 ms。示例有 4001 个状态、4000 次积分和 201 个观测。视频保留 8 秒终态，编码时长为 8.04 秒。
- ctrl[0] 为初始化目标。ctrl[k] 在第 k 次积分前写入，qpos[k] 为积分结束后读数。训练时根据目标动作定义选择下一控制区间，禁止把当前目标直接当作实测位姿。
- eef_base 形状为 N × 2 × 7，顺序 x y z qw qx qy qz。TCP 为 link6 局部 X 方向 155 mm，抓取参考中心偏移 145 mm。eef_arm 相对于各自安装点，gripper_width 是两指间距。
- 相机顺序为 cam_head、cam_left_wrist、cam_right_wrist。头部固定在机身，腕部固定在各自 link6。T_A_B 将 B 坐标变换到 A。T_base_camera 的形状为 N × 3 × 4 × 4，使用 OpenCV 光轴。T_cv_gl 描述与渲染相机之间的约定转换。

## 发布条件

当前任务要求碗发生接触并移动超过 5 cm，番茄抬高超过 10 cm，空中保持双指接触，释放后与碗持续接触，最后半秒位置、高度和速度满足阈值，另一颗番茄基本静止。阶段检查可中止执行。详细判据见 tasks/kitchen/feedback.py 和 validation.py。刚性番茄、摩擦、质量和简化碰撞为模型假设，单臂内自碰撞关闭，成功仅说明该物理模型与初态可执行。

发布前逐项核验实测关节与 URDF、相机安装关系、频率转换、图像和步号覆盖、预览视频及 CSV。缺帧、额外帧、重复区间、控制不一致、无效接触或非 PT 输出均拒收。
