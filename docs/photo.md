# 冻结场景的同机位外观实验

`photo` 只做到 visual。在现有发布库查询真实 ID，保留原版的物体、支撑、机器人标定和静置状态。新增细节以独立外观层导入，严禁据此签发抓取结果或覆盖正式场景。默认的 scene 制作、验收和发布没有改变。

## 选择外观组件

先运行 `./r2s.sh agent brief`。读父场景的物品清单、实物参考与贴图，把实拍中可观察的特征写入 profile。用下列提示指导每次制作。

> 在物体实际尺寸和机器人工作距离下重建。按制造、使用、清洁的先后解释每种痕迹。列出相机最近能看见的切口、接缝、外壳厚度、接触阴影和高光。为每项选择几何、纹理或真实光源，并说明不能由表面层解决的部分。按全景、近景、头相机、双腕检查。保留第一轮和拒收原因。固定摄影参数再改资产。缺少实拍时把结论限定为版本偏好。

以下为参数示例。将物体名换成已发布的目标。工作坐标以米计，角度为弧度。组件按场景选择，不根据场景编号推断。

```json
{
  "focus": "cup",
  "finishes": {"object/cup": "paper", "steel": "metal"},
  "daylight": 0.8,
  "side": -1,
  "power": 0.62,
  "shade": "sash",
  "micro": {"bottle": "dew"},
  "labels": [
    {"target":"cup","angle":-0.88,"z":0,"width":0.022,"height":0.028,"lines":["TAKE AWAY","ORDER 11"]}
  ]
}
```

- `finishes` 按材质名子串匹配，支持 metal、glass、paper、cloth、wood、fruit、satin。用 exclude 数组保护特殊着色器。strength 调制微表面，范围 0 到 2。视角模板优先读取 focus，views 可覆盖 wide 和 close，每项为 [eye, target, lens_mm, fstop]。
- daylight 介于 0 与 1，side 可选 -1 或 1，power 在 0 到 3 之间且不取 0。shade 可选 sash、blinds、leaves。检查遮光板的投影是否符合现场。遮光板只影响 Cycles。
- micro 支持沿物体网格采样的 dew、fiber、dust、pore。seal 接收圆杯物体名数组，仅用于最上层为水平封膜的杯。labels 以物体局部中心为基准，目标必须有连续圆柱或锥形外壁。print 数组的每张纸包含 lines 及 pose，后者为 [x,y,支撑面高度,角度,宽,高]。纸面条码是装饰。rings 与 scuffs 为世界坐标的 [x,y,z,半径] 与 [x,y,z,半宽,半深] 数组。逐项检查承托、遮挡、标签内容和工具净空。
- Isaac 只复用可表达的表面细节、标量粗糙度与重新配光。Cycles 节点图和阴影不会逐像素映射。视觉小件无独立碰撞，改变交互面、轮廓或遮挡时需重新验场。

## 执行

在同一发布版本运行，使用新的输出路径。以下命令依赖现有 Blender、Luminis、OpenCV 及项目运行环境。将 STUDY、ID、GPU、PROFILE 设为本次目录、场景、设备和配置文件。

```bash
for mode in base surface detail; do
  ./r2s.sh photo cycles "$ID" "$STUDY/$mode/$ID" --variant "$mode" --profile "$PROFILE" --gpu "$GPU"
done
for mode in base detail; do
  ./r2s.sh photo x5 "$STUDY/$mode/$ID" --gpu "$GPU"
done
common=(--base "$STUDY/base" --surface "$STUDY/surface" --detail "$STUDY/detail" --scenes "$ID")
./r2s.sh photo camera "$STUDY/photos" "${common[@]}"
./r2s.sh photo compare "$STUDY/report" --camera "$STUDY/photos" "${common[@]}"
```

STUDY 必须位于 exp_output 内。多个场景逐个完成 cycles 与 x5 后向 --scenes 传入所有 ID。x5 在拍摄前失败时可用 --attempt 2 保留原日志，已有 preview 时改用新目录。camera 对 EXR 使用相同增益及随机种子，模拟镜头衰减、色差、拜耳采样、传感器噪声、去马赛克和输出曲线，保留原始分辨率。此独立实现参考 [Visual Turing Test 的餐桌任务](https://github.com/wenhaochai/visual-turing-test/blob/main/image/prompts/img3_table.md) 和 [GPT-Astra 6.3 提交](https://huggingface.co/datasets/wchai/visual-turing-test/blob/main/submissions/gpt-astra-6.3/img3_table.tar.zst) 的方法。没有运行外部仓库代码。

## 审查

使用 web/index.html 看含 X5 原始 PNG 的对照，或打开 comparison.html 查看单文件 JPEG 版。--compact 缩小离线图片。evidence.json 保存逐图曝光诊断和元数据。白色或暗色像素占比不能衡量真假。

原版从发布的 Blender 工程用双灯重渲。surface 只改变灯光和材质，detail 增加基于 profile 的外观几何与遮光结构。分组检查相同的相机、物体位置、采样上限和输出分辨率。X5 复核原版及完整版，用所有登记的检查姿态和静置帧，检查标定、位姿、图像尺寸、16 spp 及 6 次反弹。禁用镜头后处理。不得将展示对照视为仿真数据验收。

--review 接收场景 ID 到审查记录的 JSON 映射。notes 数组依次为观察重点、局限和 X5 观察。可选 scores 中 geometry、materials、light、wear、context、camera、consistency 各给 0 到 10 分，权重分别为 20、20、15、15、10、10、10。总分至少 90，每项至少 8，blockers 为空数组、independent 为 true 且有 evidence 才满足本实验的视觉标准。缺分保持 pending。既有基准门槛和物理验收单独执行。随机隐藏版本只做相对比较。只有配对真实照片和独立观察者才能做真假测试。
