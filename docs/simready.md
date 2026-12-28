# 离线资产库和模型选择

## 缓存与模型选择

来源为 [NVIDIA SimReady Assets](https://huggingface.co/datasets/nvidia/simready-assets/tree/c87614185fef57102b9c9dc1d44b5fa7a2a5d844)，CC BY 4.0，原包保留许可与署名。缓存位于 `$REAL2SIM_ASSETS/simready/nvidia/c87614185fef57102b9c9dc1d44b5fa7a2a5d844`。`library assets` 只查本地可信索引，未做全量镜像。新基准的 `agent asset-search` 还会查询同版本的远程目录。仅有目录名的条目须先按下文完成依赖和物理索引，才能用于原生 USD 装配。

```bash
# 在当前检出的仓库根目录执行
source env.sh
cache="$REAL2SIM_ASSETS/simready/nvidia/c87614185fef57102b9c9dc1d44b5fa7a2a5d844"
./r2s.sh library assets --category apple
# 可选，复核来源清单并用 Kit 重建索引。现有索引不一致则失败并保留独立证据。
./r2s.sh library assets --index "$cache/receipt.json" --gpu 5
```

供应侧把指定版本的完整模型目录连同相对依赖放在缓存中。可信 receipt.json 的 revision 固定，assets 按模型目录名记录 category 和 sha256，后者为相对缓存根的路径到逐文件摘要。索引检查目录、单位、上轴、可见网格、材质、依赖和 PhysX 变体。当前只适配包含单个主 USD、Z 向上、可解析物理元数据和可关闭物理变体的这些模型。不要给未经检查的其他模型套同一个轮廓。

在桌装混合配方 中显式配置 usd_assets。Blender 保留摆位用的设计几何，Isaac 通过 Registration/Source 引用原始 USD，跳过该实例的 Blender 显示网格。禁用源物理变体并清除仍生效的嵌套物理 API，父级保留唯一的一套 SI 刚体和代理。核对实际展开的几何、材质和资源并拒收重复碰撞。原厂目录不变。ready.usdc 通过原路径引用资产和贴图，移动时需保留或重映射依赖。

| 客厅资产 | 变换 | 物理处理 |
| --- | --- | --- |
| 金属碗 × 2 | 外径 263.04 → 200 mm，等比缩放后高度 88.96 mm | 源质量 7.538 kg。按钢材密度、0.5 mm 假定壁厚及有效表面积估计 239.71 g/只。重新设计开放碗壁与底面 |
| 苹果 | 等比缩到直径 72 mm | 按体积缩放 232.85 → 163.81 g，忽略果梗碰撞 |
| 梨 | 从侧卧绕 X 轴转正，并沿转正后的横向重新居中 | 沿用 186.92 g，按轮廓分段做复合代理 |

摩擦与恢复系数来自源元数据。质心、惯量和碰撞为任务近似，未做实物标定。水果横向边界误差要求小于 4 mm。自建梨含果梗的垂直边界差约 29.8 mm，去掉果梗后梨身顶端仍约有 12 mm 差值，精细抓取前要重新检查接触区。布为刚性包络，部分杂物为视觉陈设。
