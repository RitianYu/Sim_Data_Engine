# 运行架构

入口为 `r2s.sh → real2sim.__main__`。Agent 先读 OWNER，再按 `harness/tools.py` 返回的 Skill 路径工作。模型服务只有接口声明，默认不会请求外部提供方。工具契约与路由可通过 `agent tools` 和 `agent route` 检查。

| 层 | 代码 | 接口与责任 |
| --- | --- | --- |
| 请求 | harness/cli.py、workflow.py、library.py | 检查输入证据、父级签收、资产版本和终点，拒绝未知字段 |
| 参考与母场景 | harness/study.py、inputs、rooms | 统一文字实拍、标定视图、外观视频和示范的参考包，冻结草稿与正式工程，按静态环境派生工位 |
| 示范输入 | inputs/video.py、harness/demonstration.py、rooms/animated.py | 帧索引、原片时钟、可选标注及母场景的观察机位 |
| 示范成片 | harness/demo_render.py、demo_fit.py、demo_report.py | 按已签收动画逐帧渲染，复核原片时间和事件，成片独立签收后导出离线比较 |
| 视觉验收 | harness/visual.py、realism.py | 按产物生成必审视图和逐项证据，签收、拒收和重新验证。historical.py 只复验旧结果 |
| 建模 | assets、backends/blender、harness/objects.py | 建立视觉源文件、标米制单位、物理代理及对象关系 |
| 仿真 | backends/isaac、robots、scenes | 加载原生本体，建立独立支架与碰撞，静置、关节响应、三机观测及可达检查 |
| 导航场景 | navigation、backends/habitat、backends/blender/export_habitat.py | 从签收母场景导出静态 GLB，检查网格穿插，构建和重载 NavMesh，原生全路线控制与 RGB，独立全网格及路线三维扫掠，独立签收 |
| 操作 | harness/trajectory.py、grasp、motion | 选择允许的规划器，按当前状态执行，保留命令、测量和反馈 |
| 验收 | tasks、motion/replay.py、motion/diversity.py | 重放、接触与支撑判据、任务成功和轨迹判重 |
| 轨迹成像 | harness/film.py、cycles.py、labels/dense.py | 按入选实测状态生成三路 RGB，复验帧映射与相机，导出同步视频 |
| 训练发布 | labels | 绑定专家画面、隔离在线决策来源、说明验收、模板和标签复验 |

## 状态与责任

参考包进入 `study.build`，草稿与修订共用 `rooms.render`。示范从同一流程生成动画母场景。母场景和成片均进入 `visual.form → assess → sign → verify`。被退回时保留目录和逐项观察。只有同一证据链复验成功后才能发布。视觉终点的 `visual` 和 `replay` 都不会授予整机物理或训练资格。详见[示范接口](demonstration.md)。

1. 视觉源与仿真代理按单位、坐标、资产版本和实例 ID 关联。库中 USD 优先保留原引用。Isaac Sim 负责工位验收和在线观测。[实测轨迹成像](trajectory-rendering.md)默认用 Blender Cycles，可选 Isaac Sim Path Tracing。比较几何、遮挡和材质，允许两种引擎有光照差异。
2. 场景工单在静置和检查后等待视觉签收。拒收保留原目录，修复后另建工单。复验需核对物理测量、审图和依赖。
3. 轨迹工单读取已签收场景。专家可访问仿真真值，独立 Teacher 只接收允许观测。任何路径都需要真实物理执行。规划成功、重放可复现和任务成功分别记录。
4. 按实际动作来源进入标注流程。模型决策和训练输入不含标定、深度或仿真真值。校准、接触、控制目标和实测状态保存在独立证据中。
5. 仅通过整轨要求和数据格式校验的样本可发布。桌装配方的 episode 结构另见[文件契约](episode.md)，禁止和原生工单互换。

更换几何、接触、物理参数或布局时重新验场、规划和重放。修改控制器或规划器时重新执行。改变本体、安装或相机时重新标定。仅视觉变化也要复核像素依赖，不能给视觉闭环轨迹套用另一条执行的图像。
