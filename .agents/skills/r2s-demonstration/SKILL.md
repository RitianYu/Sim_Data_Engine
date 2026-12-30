---
name: r2s-demonstration
description: 从机器人或人手 RGB 示范复刻场景和可见运动，支持可选的真机轨迹。
---

读 [示范手册](../../../docs/demonstration.md)。先用 agent demo 取得原始证据和 author/brief.md。只需原视频。自动区分用户是要实拍外观参考还是要复刻动作，后者即 demonstration。分析拍摄时钟和操作时钟、固定或移动机位、执行机构、夹爪、物体、遮挡、关键失败尝试与操作阶段。多段视频先检查是否同一事件和标定。

使用 r2s-create 和 r2s-visual-review，独立建模并逐轮比较。用几何尺寸和实际可见点约束相机与运动，兼容机构可用 agent demo-solve。标记未观测和推测部分，保存机位和轨迹，按视频原始时钟渲染，独立审图。将包含 demo.json 的目录传给 agent render，先做草稿再修订。原机位关键帧和新机位一同走 critique-form、review、verify。母场景签收后使用 demo-render 和 demo-fit --master，重新独立评审成片并 verify，通过后用 demo-report 发布。任何失败项都要返工。--preview 仅供诊断。不要把拟合运动、局部接触或坐标对齐冒充真实机器人记录。固定 X5 的工位、实测和重放仍按原流程，未适配的源机器人不得进入训练发布。
