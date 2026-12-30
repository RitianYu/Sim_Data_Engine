---
name: r2s-create
description: 在 Real2Sim 中从零构建新的 Blender 环境、任务物体和原生双臂场景。
---

先按 docs/harness.md 和 docs/visual-brief.md 建立参考包。环境参考使用 agent brief --request，动作示范使用 agent demo。核对实拍和高质量 PBR。测量数据只用于对照。独立从零建模，保留作者脚本与许可。用 agent render --draft 进行首轮审图，修订后用 --previous 生成全质量母场景。请独立审图者逐幅签收并 verify，派生工位时使用 agent rigs。保留每处家具调整和目标实体的记录。仅使用未看过的机位做留出检查。

从构图和功能倒推几何，写自己的 Blender author.py。根据真实用途布置操作区、中景和远景。冰箱或柜子优先利用内部原有层板，按需分层放置可操作物体，保留开口、层间净空与实际进出方向。不要为适配俯抓额外搭台或把物体全部移到外沿。地板在 z=0，场景后方为 +Y，保留相机视线和机械臂空间。使背景的尺度、照明方向、接缝与材料粗糙度合理。新世界由脚本真实生成，任务物体由 recipe 的独立刚体装配。不要把桌面交互物重复画进背景。
scene 参考 docs/harness.md 的字段和 examples/studio.json。替换示例的世界与物体，记录每个目标的完整尺寸、姿态、线性颜色与质量。先 plan 再 build。母场景和示范在 Cycles 迭代。包含原生机器人工位的 visual 还要按 docs/visual.md 在 Isaac Sim 做静态三机复核。此项不证明 scene 通过。

只确定 Pick 用途时不绑定目标和容器。把可操作动态物体与固定装饰分开。自定义层板、带滑轨的抽屉和动态物体独立外观按 docs/harness.md 的 fixture 与 skin 接口制作。多场景可由多个工作会话独立制作，主会话协调共享接口，作品和验收目录不得互相覆盖。

所有新基准按 docs/visual-brief.md 制作，保留实拍授权与来源，不将概念图当作实测。每轮留存独立的作者脚本、材质版本、Cycles 广角及操作特写，由另一位审图者记录不足再改。先确认约定的参考图，再进入 Blender。

默认关闭 GPT Image。以真实照片和三路相机中能观察到的结构为参考。多层空间给动态物体显式指定 panel，核对上下层净空和入口。保持 RoboDojo 官方 X5 本体和原装外观。一般写实要求只调整场景及灯光，只有用户明确要求更换本体材质时才选择 coated。基准必须提供 visual_manifest 和覆盖每个操作区的静态审图姿态 inspection_poses，保持相机标定和固定基座。见 docs/harness.md。

示范复刻同样先审母场景。依据参考与迭代观察修改主体、材质、光影和新机位。将动画与可复查的材料、脚本依赖一同冻结，确认每个代表时刻后才提交全片渲染。任何模式收到 rejected 时，使用 agent status 查看失败原因，在新目录修订并重新独立审图。
