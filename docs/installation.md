# 安装与运行环境

## 先运行不依赖资产的命令

从仓库根目录执行。先在独立的 Conda 环境安装编排依赖，使用绝对路径选择解释器。只使用路由、帮助和工具清单时不需要 GPU 或私有数据。

```bash
conda create -n real2sim python=3.12
conda activate real2sim
export SIM_PY="$CONDA_PREFIX/bin/python"
"$SIM_PY" -m pip install -r requirements.txt
./r2s.sh agent tools
./r2s.sh agent route adapt scene
```

## 配置完整仿真环境

在首次部署时复制 `configs/environment.example.env` 为 `configs/environment.local.env`。填入本机绝对路径，编辑后打开新 shell。使用单行 KEY=value 原文，不加引号，禁止脚本和变量展开。已导出的同名变量优先。配置文件不纳入 Git。

目前适配 Linux 上的已备妥 Luminis / Isaac Sim 5.1 运行环境。仅安装编排依赖无法启动仿真。需要独立提供以下资源，普通的空白 Isaac Sim 安装还需按此接口适配。

- `R2S_BUNDLE` 包含受信任的 `system/env.sh`、依赖和 `benchmark_deps/`。环境脚本应提供 ROOT 和 LD_LIBRARY_PATH。
- `ISAAC_CACHE` 指向已就绪的运行时，包含 ready 标记。共享检出可改用 `R2S_CACHE_DIR/<hostname>.cache`，每个文件只写一个绝对路径。
- `R2S_SIM_REL`、`R2S_LAB_REL` 和 `R2S_DOJO_REL` 分别为上述运行时内的 Conda 环境、含 third_party 的机器人依赖目录、可选的对齐评测目录。后者仅用于 RoboDojo 对照。用 `R2S_PROCESSOR_PY` 和 `R2S_CHECKPOINT` 选择 SFT 检查器。
- `R2S_X5_ASSETS` 选择原装 X5 目录。配置 `REAL2SIM_ASSETS` 后按[资产库手册](library.md)检查已签收场景。三机标定、基座、完整证据和引用路径必须与部署的资产一致。详情见[权利说明](../THIRD_PARTY.md)。

| 组件 | 运行约定 |
| --- | --- |
| 编排、验收 | 专用 Conda `real2sim`，Python 3.12，依赖见根目录 requirements.txt。用 `"$SIM_PY" -m pip install -r requirements.txt` 安装到新建的同规格环境。 |
| Blender | 5.1.1，`BLENDER` 是绝对路径，用内置 Python。 |
| 仿真 | 预置兼容的 RoboDojo Isaac Sim 5.1 发行包。`ISAAC_CACHE` 指向已就绪的运行时根，内有 ready 和 rootfs。使用其中独立的 Luminis Python 3.11、cuRobo 与 PyTorch，不将其加入编排环境。重启机器后先检查缓存。 |
| 资产 | `REAL2SIM_ASSETS` 保存基准库、支撑包、SimReady 与材质。需已授权的 RoboDojo 原生 ARX.usd 和依赖。`env.sh` 将 `R2S_LIBRARY` 固定到该根目录的 `library/`，同步设置 X5 清单。 |
| 数据发布 | 仅导出时使用专用 SuperManip 解释器和处理器检查点，见 [发布手册](labels.md)。不依赖模型推理服务。 |

```bash
source env.sh
mkdir -p exp_output
./r2s.sh agent doctor
./r2s.sh agent scenes
./r2s.sh library supports
nvidia-smi
PYTHONPATH="$PWD/src" "$SIM_PY" -B -m unittest discover -s tests
```

`doctor` 执行本地预检与签收记录复核，不验证 GPU、渲染和每个任务的成功。实际运行需看 `work/*/log`、`monitor`、`exit` 与阶段产物。GPU 使用物理编号。使用 tmux 中的独立窗口监控，避免 SSH 断线导致工作中断。

## 资产与发布

Habitat-Sim 导航场景使用单独的 `R2S_HABITAT_PY` 解释器，并通过 `navigation doctor` 检查。详细安装和运行参见 [导航场景](navigation.md)。

- 正式场景和 X5 使用同一[发布入口](library.md)。用 `./r2s.sh agent verify library:pick100_S011 --baseline` 做单场检查，`./r2s.sh library verify` 复验全库。`agent scenes` 只列出已签收的场景。
- 整库通过生产工单发布，单场实验放在 `exp_output/`。从 `examples/sunroom.json` 制作的独立客厅通过签收后，可用 `./r2s.sh agent publish "$RUN" --name sunroom --output "$job/export"` 将独立副本导出到资产根目录以外，后续按绝对路径引用。其他定制场景直接使用验收目录。
- 单独打包本体前先复核原生 X5 同动作与静态结果，再运行 `./tools/package_x5.sh "$verified_manifest" "$staging/rig"`。只向新目录写入，Kit 内置 MDL 在实际渲染时复验。
- 缺库时准备已签收资源，禁止用历史目录临时替代。编译缓存放 `runtime/`，正式训练数据放 `$R2S_DATA`。请勿提交私有原片、完整模型、运行产物或凭据。首页只使用已经授权的文档预览。

## 复验与回放

在运行目录外新建输出页，传入已验收的候选目录。运行时使用 `motion report` 查看原始动作与反馈。多条专家轨迹也可通过下列命令生成离线页面。

```bash
source env.sh
export PYTHONPATH="$PWD/src"
./r2s.sh motion verify "$candidate/run" --replay "$candidate/replay"
./r2s.sh motion report "$candidate/run" --replay "$candidate/replay" --output "$job/trajectory.html"
"$SIM_PY" tools/review/grasp_review.py "$candidate" --output "$job/grasp.html"
```

页面包含执行后反馈，仅限验收。禁止把它作为 Teacher 的观测来源。绑定回环地址提供查看服务时，仅服务独立的报告目录。
