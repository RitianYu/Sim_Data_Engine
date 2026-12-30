# Real2Sim

[English](README.md) · **简体中文**

Real2Sim 可以根据文字描述、多视角影像或操作示范，在 Blender 中创建可编辑的三维场景。

## 三类输入

在 Codex 中打开仓库，试试下面的提示词。使用照片或视频时，附上文件或写明路径即可。

### 1. 纯文本提示词

> 在窗边摆一张橡木书桌，桌上放一盏黄铜台灯、几本旧书和一罐薄荷糖。让机器人用右臂把糖罐挪个位置，给我看头部和双腕相机的画面。

[![机器人在窗边书桌上移动薄荷糖罐，三路相机同步播放](docs/media/desk.webp)](docs/media/desk.mp4)

**从左到右依次为头部、左腕、右腕相机**。三路画面来自同一条在 Isaac Sim 中验证过的轨迹。[查看三路视频（MP4）](docs/media/desk.mp4)

### 2. 多视角照片或环境视频

> 根据这组照片还原厨房和用餐区。先从原来的拍摄位置逐一渲染，再把镜头推近，让我看清餐桌上的细节。

[![餐厨间的四组同机位对照，左侧为实拍，右侧为 Blender 渲染](docs/media/kitchen.webp)](docs/media/kitchen.mp4)

**左侧为 ARKitScenes 实拍，右侧为 Blender 同机位渲染**。

这个房间使用了 10 张带相机内参和位姿的照片。深度图可选。只有未标定的照片或视频时，需要估计机位和场景尺度。[查看 Blender 运镜视频（MP4）](docs/media/kitchen.mp4)

### 3. 操作示范视频

> 还原视频里的工作台，以及机器人把画刷放进托盘的动作。保留原片的动作节奏，把实拍和复刻放在一起同步播放。

[![工作台上的机器人操作，左侧为真机原片，右侧为同步复刻](docs/media/workbench.webp)](docs/media/workbench.mp4)

**左侧为真机 RGB 视频，右侧为 Blender 复刻**。

可以提供机器人或人手操作视频，机器人关节轨迹标注可选。这个示例只用视频估计动作，尚未验证机器人能否按这条轨迹实际执行。[查看同步对照视频（MP4）](docs/media/workbench.mp4)

## 工作流程

![三类输入共用 Blender 建模和视觉验收流程。示范视频可以按原片时间回放。机器人任务需另行通过 Isaac Sim 执行和重放验证，再渲染三路相机画面。](docs/media/pipeline.zh-CN.svg)

[代码架构](docs/architecture.md) · [场景制作与验收](docs/harness.md) · [相机标定](docs/arkitscenes.md) · [操作示范](docs/demonstration.md) · [轨迹渲染](docs/trajectory-rendering.md)

## 快速安装

在仓库根目录安装命令行工具，查看可用命令。

```bash
conda create -n real2sim python=3.12
conda activate real2sim
export SIM_PY="$CONDA_PREFIX/bin/python"
"$SIM_PY" -m pip install -r requirements.txt
./r2s.sh agent tools
```

渲染前，按[配置示例](configs/environment.example.env)填写 Blender 和相机运行环境的路径。验证机器人操作还需要 Isaac Sim 和 X5 资产。详见[安装指南](docs/installation.md)和[更多用法](docs/usage.md)。

室内导航场景也可从已签收的 Blender 母场景派生至 Habitat-Sim，生成 NavMesh、配置导航 agent 并验收原生 RGB。入口为 `./r2s.sh agent route create scene --simulator habitat`，详见 [Habitat 导航场景](docs/navigation.md)。

## 致谢

感谢 [Visual Turing Test](https://github.com/wenhaochai/visual-turing-test) 项目团队。
