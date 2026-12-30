# 输入和交付

用户可以从文字、环境实拍或带动作的示范开始。前两类属于 prompt，后一类属于 demonstration。三类都使用[统一视觉验收](harness.md#三种输入共用一套视觉验收)。视频只用于描述环境时提取有代表性的帧，按 photos 或已标定的 capture 建立参考包。需要同时还原动作时按[完整示范流程](demonstration.md)处理。

Agent 先记录原始需求、应保持的属性和允许变化的因素。输入意图、生产方式、交付终点及规划器彼此独立。

- 新场景同时记录[视觉参考来源](harness.md#基准场景逐项对照)。text 使用实拍目录，photos 对应未标定照片，posed 指向已准备的 capture。三者共同使用 agent brief 和 agent render，引用原工单进入后续阶段。reference_kind 独立于 input_mode，不改变规划器。
- `prompt` 可组合文字、图片和视频。工单的 `images`、`videos` 是路径列表，相对工单解析。涉及媒体时在 `evidence_notes` 写明来源、尺度依据、遮挡与不确定性。生成参考图须用户选择并标明合成来源。仓库不会自动调用外部模型。
- [三维数据集输入](arkitscenes.md)接受多视角 RGB、内参与位姿，允许部分或全部缺少深度。ARKitScenes 另可使用原生标注和轨迹。`scan` 负责准备证据与单独测量，`agent` 管理验收与工位派生。
- `demonstration` 最少提供一段 RGB 视频。按[示范手册](demonstration.md)使用 `agent demo`，默认来源为 robot，人手用 human。场景工单填写视频、示范者和证据说明，`annotations` 文件列表可省略。进入整机执行前仍须验证时间同步、坐标对齐和对应任务的重定向支持。通用专家工单当前会拒绝无适配器的示范，不能静默改为纯专家轨迹。
- `create` 提供创作脚本和物体描述。`adapt` 依据签收目录或库中基准修改，`batch` 为同一个基准派生多条独立工单，详见[增广](variants.md)。内置 `lounge_sunroom_001` 是客厅设计配方，`library:pick100_S011` 是正式库中的书房窗台。用 `collections/pick/scenes.tsv` 查询其他已验收 ID。
- `visual` 停在视觉资产。`scene` 增加仿真静态验收。`trajectory` 增加操作执行和重放。`dataset` 还要求按同一次实测补渲、标注、发布和复验。路由能为所有终点提供指导，执行接口随阶段改变。
- 用户选择 cuRobo 或 GPT。若指定的规划器、物体或任务缺少适配器，说明缺口并保留已完成的交付。

创建、改造和轨迹工单的字段分别见[场景](harness.md)和[抓放](grasp.md)。只在明确复现桌装模板时才读取[配方输入](recipes.md)。

## 外观视频

当用户给出一段绕房间拍摄的视频且只要求复刻环境，在 brief 的 JSON 中用 `video` 替代 photos。以下字段可直接用于 `./r2s.sh agent brief --request request.json --output exp_output/room-from-video`。未标定的帧只作为外观参考，不读取机器人运动，提供标定时应优先使用 capture。

```json
{"id":"studio","artist":"room-artist","prompt":"复刻工作室的材料和物件布局","video":"tour.mp4","count":10,"source":"室内环绕实拍","license":"仅供内部制作"}
```
