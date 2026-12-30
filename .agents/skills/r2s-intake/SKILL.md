---
name: r2s-intake
description: 分析 Real2Sim 的自然语言场景与机器人任务，确定输入来源、父场景、保留约束和交付终点。
---

写下原始 prompt 和可核对的条件。区分“抓取意图”和“要交付抓取轨迹”。对仅做到 scene 的要求不要规划动作。
用户说用于 Pick 而未指定目标时，使用 purpose=pick，允许多个候选物体且不要求容器。已有场景改为 Pick 时清除父场景操作角色，保留原物理布局。
带位姿和内参的多视角 RGB 先用 `scan ingest`，允许缺少部分或全部深度。ARKitScenes 原始输入用 `scan prepare`。先读 [实拍房间的输入与验收](../../../docs/arkitscenes.md)。核对单位和坐标系，确认哪些图留作检查，再按 create 路线制作。
文本、图片和只用来参考外观的视频可叠加为 prompt。要求还原动作的视频选 demonstration，读取[示范流程](../r2s-demonstration/SKILL.md)。记录 human 或 robot，标注可省略。检查用户提供的证据，图像合成等模型默认关闭。视觉复刻允许注明相机、深度和轨迹的估计与歧义。整机任务执行前必须证明标定、时间和坐标系可用。
确定 create、adapt、batch 与 visual、scene、trajectory、dataset。只有歧义会改变交付且资料不足时才询问。读 OWNER.md 规定的路线与 docs/harness.md。

明确用户是否要求按实拍精修、是否授权生成概念图和是否先等确认。将参考用途、物品数量、材质、支撑和可改范围交给场景作者。实拍与合成图分别登记。

默认按 docs/visual-brief.md 制作高真实感基准。纯文本也由作者负责查找可用实拍，不要求用户另外写提示。分别列出头部与腕部要检查的物品、支撑和照明。

纯文本无须另请用户找图。按 r2s-references 选择合法实拍，带标定输入按 r2s-calibrated 准备。参考类型独立于意图和终点。按 docs/harness.md 从环境参考 agent brief --request 或示范 agent demo 进入同一套制作和验收。
