# 基准场景的资产检索与复用

每个新基准都走这条路线，包含只到 visual 的委托。Codex 把自然语言拆成操作物、容器、接触面和装饰品，先查已验收库并联网检索，用实拍选择最适合操作区近景的资产。无需用户手填工单或再次确认下载。单纯改变布局时保留已签收的原件。用户明确指定某个资产、要求离线或只做盘点时遵守约束，不能补造联网记录。没有检索证据时只报告实际完成的检查。

[统一视觉流程](harness.md#基准场景逐项对照)默认从空白工程独立建模并优先检索许可明确的高质量 PBR。不要复用输入数据集的网格或照片纹理。记录选材、纹理尺度与许可到 design.json 的 materials。保留下载和查询回执。下面的成品优先级适用于明确复用外部成品的工单。手写 visual_manifest 的 sourcing 回执仍须覆盖每个任务物体及支撑面。

## 1　建模前查询

`object/` 使用工单里的物体 ID。操作物、目标和容器必须覆盖，纯布景物体可选用 `decor/`。`support/` 使用物体实际所在的面板 ID，不是家具名称。多层搁板逐层列出，可复用同一份资源。内置工作面把设计 ID 也写进模型关键词，例如 `live_edge` 的面板叫 `slab`。同一工单的不同部件可以合并查询。

```bash
mkdir -p exp_output || exit 1
job=$(mktemp -d "$PWD/exp_output/source-XXXXXXXX") || exit 1
cat > "$job/needs.json" <<'JSON'
{
  "object/apple": {"model":["red apple","apple"],"material":"fruit"},
  "support/shelf": {"model":["fridge shelf","refrigerator shelf"],"material":"plastic"}
}
JSON
./r2s.sh agent asset-search "$job/needs.json" --output "$job/look"
```

只用公开英文素材关键词，不发送用户图片、原始任务或内部名称。`look/search.json` 保存时间、目录地址、成功与失败、查询词、候选短名单、来源与许可。每组最多展示六项，词组按名称和标签匹配，先检查结果是否同类，必要时换关键词在新目录重查。服务不可用要单列；主要线上模型目录全不可用时不允许出具回执。自制时也要有至少一个成功的在线材质查询。搜索引擎未命中不能证明全网没有该资产。

|优先级|使用条件|核对重点|
|---|---|---|
|P0 内部已验收|已登记的外部模型、贴图包或有验收记录的支撑面适配当前用途|前次使用距离、尺寸、接触轮廓、版本与依赖|
|P1 实物扫描或高质量 PBR 模型|Poly Haven、Google Scanned Objects 等有合适成品|背面和底面、UV 接缝、过曝、烘焙阴影、腕部视距下的纹理精度|
|P2 SimReady|NVIDIA 的原始 USD 在当前管线可用|保留原始依赖，查单位、物理变体、材质和碰撞|
|P3 Blender 自制几何配 PBR|成品形状、尺寸、许可或导入质量不符合场景|优先 Poly Haven 或 ambientCG 高质量实拍纹理，匹配真实纹理尺度|
|P4 自制几何配程序化材质|贴图不适配，例如需要控制透光的透明薄片|另写原因和物理光学依据，复核三机近景|

优先级用于取舍。分辨率、下载次数、SimReady 标签都不能代替逐件审图。按实际用途检查许可、作者及衍生品要求。Poly Haven 与 ambientCG 的 CC0 素材仍保留来源，API 使用须遵循各自条款。GSO 以逐件许可和包内署名为准，保留相关文件。NVIDIA 使用固定版本的远程目录和本地已核验索引。远程目录仅作线索，未索引的条目须按 [SimReady 手册](simready.md) 完成原生 USD 依赖和 Kit 检查，不可冒充可直接使用的 Blender 模型。原生装配需要对应的配方支持。原始资产、视觉外观和 PhysX 先验分别记来源。

## 2　选择和下载

读取 `look/search.json` 后填写自动生成的 `look/choices.json`。只选返回的候选 ID。以下是格式示例，实际以本轮候选与审查为准。

```json
{
  "object/apple": {
    "model":"polyhaven:food_apple_01", "material":null,
    "reason":"果梗、非对称轮廓和果皮适合近景，保留原贴图。", "skip_models":"", "skip_pbr":""
  },
  "support/shelf": {
    "model":null, "material":"ambientcg:Plastic010",
    "reason":"按内胆嵌槽制作前沿，塑料纹理只用于边框。",
    "skip_models":"可访问目录未找到匹配卡扣间距、槽深和前沿形状的成品。", "skip_pbr":""
  }
}
```

放弃更高优先级的模型或自行建模时填写 `skip_models`。自制且不使用贴图时还需填写 `skip_pbr`。写清关键候选、与实拍的差异和具体淘汰依据。不得只写“质量差”。相同模型可跨多个对象共享。优先使用已验收版本，必要时提高分辨率后重新审图。

```bash
./r2s.sh agent asset-fetch "$job/look" --resolution 2k --output "$job/sourcing.json"
```

默认 2k，可选 1k、4k。扫描包和已经验收的包保留原生或已登记精度。检查实际像素和模型规模。若版本不可用，记录故障，另选版本或候选，重新生成回执。命令只获取已选包，保留依赖、许可与逐文件摘要，已缓存的包校验后直接复用。目录 `$REAL2SIM_ASSETS/visual/packages` 按来源与版本隔离。临时包不会作为成功资产。不要运行下载包内的代码。无需复制原件到仓库。

## 3　交给 Blender 和验收

在 [visual_manifest](harness.md) 顶层添加 `"sourcing":"sourcing.json"`，路径相对清单。`assets` 继续登记其他本地输入。`agent plan` 和 `agent build` 核对检索、选项、回退理由、实际操作物、承载面及文件摘要。无 visual_manifest 的最小工单只能做功能检查。历史签收结果可以离线复验，`asset_sourcing: null` 表示未提供这项证据，不能登记为新验收件。

Blender 的 author.py 自动获得 `assets`。独立制作 Cycles 预览时在 Blender 里以 `runpy.run_path` 加载 `src/real2sim/backends/blender/sourced.py`，用 `Assets(回执路径)` 获得相同工具。示例省略姿态、尺度、碰撞与 UV 的适配。

```python
bpy.ops.import_scene.gltf(filepath=str(assets.path("object/apple")))
for obj in bpy.context.selected_objects:
    if obj.type == "MESH":
        obj["prop"] = "apple"
trim.data.materials.append(assets.material("support/shelf"))
```

GSO 用 `bpy.ops.wm.obj_import`。动态物体要设 `skin: true`，网格在物体局部坐标系中，勿重复放入背景。成品支撑包沿用原生设计 ID；定制支撑几何走 fixture。`assets.material` 连接颜色、粗糙度、OpenGL 法线及可用金属度。自行检查 UV 尺度和接缝。Blender 导出前沿已连接的材质节点检查选中模型的贴图及 PBR 三通道，导出后复查各 USD 层的纹理路径和文件摘要，记录 `world/asset_bindings.json`。标准节点检查针对直接连接的源图，嵌套节点组或重新烘焙的材质须先适配。支撑与固定布景共享世界层，仍需审图核对实际贴图位置、几何和 USD 转换结果。

仅 visual 交付时保留检索回执和视觉检查，不登记为已验收 scene。完整基准须经过独立看图、静态物理和基准复验，然后执行以下命令。

```bash
./r2s.sh agent verify "$run" --baseline
./r2s.sh agent asset-register "$run"
```

只有已通过的基准中选用的下载包才能登记到 `visual/verified`。登记保留首次通过的场景和版本，不改原件。内置支撑面、SimReady 分别使用原有索引。自制几何保留在原场景，独立支撑包按 `library build-support` 的设计规范入库。下次制作仍需确认适用尺度、材质和物理属性。
