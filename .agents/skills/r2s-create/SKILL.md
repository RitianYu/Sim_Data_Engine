---
name: r2s-create
description: 在 Real2Sim 中从零构建新的 Blender 环境、任务物体和原生双臂场景。
---

带已标定多视角输入时，先按 [实拍房间](../../../docs/arkitscenes.md) 执行 `scan brief`。优先独立制作几何，可复用许可明确的材质。只看建模机位，用 `scan render --draft` 迭代，完整输出后标明已见机位。派生工位独立记录家具调整和目标实体。该路线的几何来源依照实拍房间约束。

常规创作先执行 `./r2s.sh agent brief`，按 r2s-assets 和 docs/asset-sourcing.md 完成联网检索、选材、下载或缓存复用。visual 和 scene 都按此顺序。使用已选模型，在缺少合适模型的地方按实拍制作几何并优先贴 PBR。将选择回执写入 visual_manifest.sourcing。保留用来审图的 Blender 输入与独立材质记录。
从构图和功能倒推几何，写自己的 Blender author.py。根据真实用途布置操作区、中景和远景。冰箱或柜子优先利用内部原有层板，按需分层放置可操作物体，保留开口、层间净空与实际进出方向。不要为适配俯抓额外搭台或把物体全部移到外沿。地板在 z=0，场景后方为 +Y，保留相机视线和机械臂空间。使背景的尺度、照明方向、接缝与材料粗糙度合理。新世界由脚本真实生成，任务物体由 recipe 的独立刚体装配。不要把桌面交互物重复画进背景。
scene 参考 docs/harness.md 的字段和 examples/studio.json。替换示例的世界与物体，记录每个目标的完整尺寸、姿态、线性颜色与质量。先 plan 再 build。visual 单独创作时用 Cycles 迭代，定稿后按 docs/visual.md 在 Isaac Sim 做静态三机复核。此项不证明 scene 通过。

只确定 Pick 用途时不绑定目标和容器。把可操作动态物体与固定装饰分开。自定义层板、带滑轨的抽屉和动态物体独立外观按 docs/harness.md 的 fixture 与 skin 接口制作。多场景可由多个工作会话独立制作，主会话协调共享接口，作品和验收目录不得互相覆盖。

所有新基准按 docs/visual-brief.md 制作，保留实拍授权与来源，不将概念图当作实测。每轮留存独立的作者脚本、材质版本、Cycles 广角及操作特写，由另一位审图者记录不足再改。先确认约定的参考图，再进入 Blender。

默认关闭 GPT Image。以真实照片和三路相机中能观察到的结构为参考。多层空间给动态物体显式指定 panel，核对上下层净空和入口。保持 RoboDojo 官方 X5 本体和原装外观。一般写实要求只调整场景及灯光，只有用户明确要求更换本体材质时才选择 coated。基准必须提供 visual_manifest 和覆盖每个操作区的静态审图姿态 inspection_poses，保持相机标定和固定基座。见 docs/harness.md。
