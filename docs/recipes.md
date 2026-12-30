# 桌装配方的请求格式

使用 `./r2s.sh recipe inspect tests/fixtures/recipes/tomato.json` 解析本机文件、检查图片和视频首帧并输出来源记录。它不启动仿真。请求采用 JSON，文件路径相对于请求文件，标定文件中的 source 相对于标定文件。已归档的配方输入和已发布清单保持原样，可供 verify 和 view。

## 先决定是否用示范引导机器人，再决定交付层级

| input_mode | 输入 | 运动规划 |
| --- | --- | --- |
| prompt | 文字、图片数组 images、视频数组 videos 至少一种，可自由混合。可附场景标定 | 没有动作标注，专家根据任务和布局规划。视频即使拍到了机械臂也不会触发轨迹引导 |
| demonstration | 至少一个视频，demonstrator 取 human 或 robot，可附时间对齐的 motion_reference 或原始 annotations。允许附图片和文字 | 从标注提取运动约束，保留时间和坐标来源。没有适配器时只能停在资产阶段，禁止悄悄使用纯专家 |

两类均要求 version=2 和明确的 task。新建场景使用 mode=create。厨房 tomato_in_bowl 支持 procedural 和完整流程。客厅 apple_transfer 支持 visual 和 scene，可选[纯文本](../tests/fixtures/recipes/lounge.json)、实拍与编辑图或原生 USD 混合版。用 `--through visual --preview final` 启动 Cycles 审图。修改文字不会自动改写几何。已有客厅可用 [adapt 和 batch](variants.md) 派生，继承基准的证据与资产。纯 library、自动生成参考图和任意媒体重建仍未实现。

混合版要求 `asset_source=hybrid`，`usd_assets` 将设计资产 ID 映射到固定版本中的模型 ID，同类实例共用替换。当前配置适配 apple、pear 和 spun_steel_200。visual 保留 Blender 占位造型，切换到 scene 后才装入 NVIDIA 的几何和材质。运行 `./r2s.sh library assets` 查看本地候选。详见[原生 USD 工作流](simready.md)。

### 文字与混合媒体

文字示例见 [原番茄任务](../tests/fixtures/recipes/tomato.json)。厨房任务没有媒体时需提到番茄和碗，按显式厨房模板建模。有媒体时，inspect 可独立工作，实际建模还需提供与其中一个文件对应的 scene_evidence。当前没有通用的视频或图片三维重建器。

```json
{
  "version": 2, "mode": "create", "input_mode": "prompt",
  "task": "tomato_in_bowl", "prompt": "左臂推碗，右臂将番茄放入碗中",
  "images": ["kitchen.jpg", "closeup.jpg"], "videos": ["table.mp4"],
  "scene_evidence": "objects.json",
  "reference_generation": {"enabled": false}
}
```

将参考图与实拍证据分开保存。未来可对任意 prompt 组合启用 GPT Image，选择补图数量、主图、视角和复用策略。合成图只用于创作和审查。客厅参考版由智能体在会话中调用 GPT Image，重放时只读取现有参考文件。合成图没有提供机器人参数或度量几何。第一阶段不会联网或将真实素材发给图像服务。

### 带动作示范的输入

```json
{
  "version": 2, "mode": "create", "input_mode": "demonstration",
  "task": "tomato_in_bowl", "demonstrator": "robot",
  "prompt": "参考视频中的搬运路径，将番茄放入碗中",
  "videos": ["table.mp4"], "scene_evidence": "objects.json",
  "motion_reference": {
    "source": "table.mp4", "path": "aligned_tcp.npz", "frame": "x5_base", "point": "tcp"
  },
  "annotations": {"camera": "calibration.json"}
}
```

- annotations 保存原始手部、EEF、标定或动作文件引用，路径必须非空。仅有尚未适配的原始标注也可以做 visual 或 scene。需要动作时必须提供 motion_reference，其 source 指向本次 videos 的一项，path 是已对齐的 NPZ。视频和标注的真实同步、坐标标定由提供方负责。
- 当前适配器要求 t 为严格递增的秒数数组，eef_base 形状为 N × 2 × 7。按左、右顺序给出统一 X5 基座下的 TCP 米制 XYZ 位置和单位四元数 WXYZ。人类示范先把手部轨迹重定向到同一 TCP 定义。系统不会把像素、关键点或未标定的相机坐标直接当机械臂位置。
- 番茄专家将已裁切的完整示范线性对齐至 8 秒。由参考姿态将 TCP 换为抓取中心，变换至世界坐标，按 100 Hz 采样。抓取中心位置的参考权重前 0.3 秒从 0 升至 0.5，其余由专家给出。朝向、夹爪、时序仍由专家控制，IK 后插值至 500 Hz。该权重是本任务的实现选择。记录在 plan/waypoints.json 中。轨迹摘要、坐标或关节检查失败时拒绝执行。只有经 PhysX 验证的实测结果才可发布。
- 这只是一个位置先验示例。复杂操作后续接入 GPT 理解关键帧、接触事件和动作阶段，技能层处理姿态、速度、相对物体路径、双臂交接与失败恢复。当前不具备从无标注视频直接学习通用操作的能力。

### 场景证据

上述两个例子中的 objects.json 可使用相同结构。示例为世界桌面坐标，单位米。当前番茄相对模板每轴允许变化 20 mm，碗每轴 1 mm。缺标定或超出专家能力范围会失败。

```json
{
  "source": "table.mp4", "frame": "world_xy_m",
  "objects": {"tomato_A": [0.166, -0.113], "bowl": [-0.067, -0.180]}
}
```

### 选择停止位置

| --through | 已完成 | 尚未执行 |
| --- | --- | --- |
| visual | Blender 工程、网格、物理描述和包围盒预检 | Isaac Sim、机械臂操作、最终渲染 |
| scene | 在 Isaac Sim 中组装场景，双臂保持静止进行重力测试，厨房 3 秒、客厅 6 秒，导出 scene/ready.usdc | 抓放、最终渲染 |
| trajectory | 打开已验收 USD，规划、PhysX 执行、反馈和实测状态验收 | 最终渲染 |
| dataset | 三摄像头 PT、索引、视频和清单 | 默认完整发布 |

按需使用 `./r2s.sh recipe resume <episode> --through <终点>`。保留检查通过的中间文件，在原目录向前执行。更改输入、标定或物理配置须新建运行。
