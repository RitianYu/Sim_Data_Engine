---
name: r2s-assets
description: 为 Real2Sim 检索、复用或制作支撑面与任务资产，核对真实尺寸、物理来源和支架净空。
---

每个新基准必须先读 `docs/asset-sourcing.md`，默认联网，无需再问。先拿到操作物与支撑面 ID，前往已验收库和公开目录查模型和材质，之后才进入建模。只改变布局时原件不动，增换资产只查变更部分。

1. 按 `object/<id>` 和 `support/<panel>` 批量整理英文模型同义词和材质词。运行 `./r2s.sh agent asset-search NEEDS --output DIR`。核对 search.json 的候选、许可、来源、尺寸、可用贴图、最近视距、坐标和依赖。查询故障须记录，不能算作无匹配结果。
2. 先选合适的已验收资产，再选高质量扫描或完整 PBR 模型，再考虑可用的 SimReady。填 choices.json，写明选择及弃用优先项的具体依据。没有合适模型才在 Blender 自制，优先选择高质量 PBR 贴图，程序化材质最后考虑。分别填写 skip_models 与 skip_pbr。
3. 用 `./r2s.sh agent asset-fetch DIR --output sourcing.json` 直接下载选中项并复用完整缓存。不要执行下载的脚本，不向外发送用户数据。将回执路径填进视觉清单 sourcing。近景复核 UV、法线、粗糙度与实际材质绑定。基准验收通过后运行 `./r2s.sh agent asset-register RUN`，仅下载的候选不可当成验收件。

先用 ./r2s.sh library supports 和 ./r2s.sh agent scenes 查库存。核对资产身份、版本、材质、坐标轴及尺寸。复用采用只读引用。支撑几何见 src/real2sim/assets/designs.py。生成缺少的支持项用 library build-support，增加设计时同步写 Blender 建模、接触面与框架代理，并验证后入库。不能拿旧 x5_stand 替代独立升降架。安装板默认 0.729 m，其余尺寸由 robots/stand.py 派生。
区分交互刚体、固定工作面与仅供观看的布景。质量、摩擦、惯量的依据写入物理描述。原生 SimReady 资产保留 USD 与来源，按 docs/simready.md 检查。不要让无碰撞装饰侵入操作区。外部模型接口见 harness/tools.py，全部关闭。

按 docs/visual-brief.md 核对原始模型、贴图、物理参数各自的来源与适用距离。近景资产在 USD 装配后复查实际材质连接，优先修正操作物和工作面的细节。
