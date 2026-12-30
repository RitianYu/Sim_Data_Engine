---
name: r2s-augment
description: 为 Real2Sim 一个基准产生多个布局或多个工作面变体，独立校验、拒收和统计。
---

明确数量、变化项、锁定项、采样分布或确定性列表，预先定义差异阈值。每个变体有独立配方、目录和审图结果。对同工作面的多布局逐条走 adapt，循环结束检查数量、去重与失败原因。多种不同工作面可用 configs/lounge_supports.json 的 library support-scenes 快速静态筛选，再按 adapt 验收选中项。支架高度通过 stand_height_m 控制。
不要要求复用父级轨迹。需要轨迹时为每个合格布局独立规划。记录总尝试数、接受数和成本。

新批量生产使用已通过 `agent verify RUN --baseline` 的基准。依照 docs/visual-brief.md 逐个复核变化区域，不能把父级视觉判断直接赋给变体。既有历史实验复现独立记录。

对需要多维变化的 Pick fixture，先查 docs/variants.md，用 agent augment。先核对库内物体与真实支撑面，按需指定 --relations 和 --disks。保留原装本体、腕部挂接和相机内参，每个实例单独记录头部标定与刚性安装。用 agent occlusion 辅助区分物体和双臂遮挡。不要把承托关系、物体可见和静态可达混为一个通过率。统计首次通过、重试、设备问题、物理有效分母和最终签收数。未要求轨迹时止于 scene。

为新的作者或适配者登记 artist。在每个结果上独立检查所有新视角与必需项，必要时补充静态腕部近景。
