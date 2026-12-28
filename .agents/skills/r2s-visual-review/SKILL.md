---
name: r2s-visual-review
description: 检查 Real2Sim 的 Blender 或 Isaac 渲染，依据原始 prompt 记录接受或修订决定。
---

每个场景以接近实拍为目标。比较自然光方向、表面纹理与尺度、反射、高光和遮挡，查看近景细节与接触阴影。物理通过但材质或光照明显失真时保留首版并修订。
亲自读取图像。scene 看 preview/room.png、top.png、cam_head.png 和两幅 cam_*_wrist.png。room 与 top 是检查视角。逐项检查物体数量、方向、材质、支架、主题和空间关系，排查穿插、重复、悬浮、缺贴图、曝光异常。目标应在头部可见，腕部无须在初始帧都看到目标。使用远程图片读取或将 PNG 直接通过 SSH 管道在内存中显示，保持远程存储。
先核验 physics，再用 agent review 记录具体观察和局限。拒绝时说明需要修改的几何或材质。仅 visual 时按 docs/visual.md 进行 Cycles 检查和 Isaac Sim Path Tracing 静态复核，跳过物理验收。每个定稿版本都要读头部、左腕、右腕原图，分别记录操作物、支撑结构与夹爪可见的细节及缺陷。scene 已有同版本三机图时直接复用。不要依据文件存在或像素统计代替看图。

每个新基准均遵循 `docs/visual-brief.md`。用 `agent critique-form RUN` 生成覆盖基础视角和各审图姿态的空表，填妥后通过 `agent review ... --critique FILE` 提交。图像哈希绑定的是原始 PNG。未经授权的生成参考、缺失的复渲或未消除的严重缺陷不得签收。分别报告照片感与 scene 状态。

逐个检查 preview/inspection/<name>/ 的三路图和相机记录，区分初态可见性与近看效果。确认包装顶部、指垫、玻璃及接触区的关键变化确实进入观测。不要把 inspection_fk 当作机器人运行结果。

基准按 docs/harness.md 的 baseline 表逐件对照实拍，检查最弱视角。缺乏近景或不达标时修订。基准 scene 须用 `./r2s.sh agent verify RUN --baseline` 复验。visual 使用同样标准手工检查。复核每个操作物和真实承载面的 sourcing 选择及回退理由，对照 world/asset_bindings.json、导出 USD 依赖与三机近景。检查接缝、实际比例、光照下的法线和粗糙度，不能靠文件分辨率判定质量。基准复验通过后执行 `./r2s.sh agent asset-register RUN`。
