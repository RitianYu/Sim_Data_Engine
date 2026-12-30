---
name: r2s-visual-review
description: 检查 Real2Sim 的 Blender 或 Isaac 渲染，依据原始 prompt 记录接受或修订决定。
---

每个场景以接近实拍为目标。比较自然光方向、表面纹理与尺度、反射、高光和遮挡，查看近景细节与接触阴影。物理通过但材质或光照明显失真时保留首版并修订。
亲自读取图像。scene 看 preview/room.png、top.png、cam_head.png 和两幅 cam_*_wrist.png。room 与 top 是检查视角。逐项检查物体数量、方向、材质、支架、主题和空间关系，排查穿插、重复、悬浮、缺贴图、曝光异常。目标应在头部可见，腕部无须在初始帧都看到目标。使用远程图片读取或将 PNG 直接通过 SSH 管道在内存中显示，保持远程存储。
遵循 docs/visual-brief.md。独立审图者先查原始要求和实拍，分开评估 Cycles 和原生三机。运行 agent critique-form DIR，按实际图像逐图填写 views，按原始视图键填写 requirements 的 view，逐项填写 inspection。所有 finding 给出图中位置与判断，pass 为布尔值。记录 limitations 和 blockers。物体和支撑面必须引用腕部近照。不得代填未看图的判断或通过修改署名代替独立审阅。

按 docs/harness.md 用 agent review --critique 和 agent verify 完成签收。缺失、错配、明显合成痕迹均拒收，复查使用新目录。visual 到此停止。scene 需通过原物理审计与原生相机评审，交付新基准还要 verify --baseline。
