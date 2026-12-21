# MC Cube Workflow

**给 Minecraft 模组作者的 Codex 插件**，用于规划角色、验证旋转方块共边、检查贴图，以及在 Blockbench 中定位动画穿模和切换跳变。

[下载 v0.7.0 Beta 1 测试包](https://github.com/yumeDusk/mc-cube-workflow/releases/download/v0.7.0-beta.1/MC-Cube-Workflow-v0.7.0-Beta1.zip) · [安装与卸载教程](https://github.com/yumeDusk/mc-cube-workflow/blob/v0.7.0-beta.1/checks/START.md) · [版本说明与校验值](https://github.com/yumeDusk/mc-cube-workflow/releases/tag/v0.7.0-beta.1) · [反馈问题](https://github.com/yumeDusk/mc-cube-workflow/issues/new/choose)

这是本地 Codex 插件，不要放进 Minecraft 的 `mods` 目录，也不要从 Blockbench 的插件菜单安装。它可以从一张参考图开始整理设计，也可以直接检查已有工程。图片生成依赖宿主能力或外部供稿，插件不会一键交付完整角色或游戏资源包。

## 第一次使用

1. 下载上面的测试包，**不要选 GitHub 自动生成的 Source code**。完整解压到可长期保留的独立目录，确认能看到 `START.md`、`.agents`、`plugins` 和 `samples`。
2. 在该目录打开 PowerShell。需要支持 `codex plugin add` 的 Codex CLI（实测 0.141.0）和 Python 3.11+。第一项测试不用安装 Blender、Blockbench 或 Python 第三方库。
3. 核对本地来源后，运行以下命令。它们向当前用户的 Codex 配置添加本地插件，不会将插件发布到公共插件目录。

```powershell
codex plugin marketplace add .
codex plugin add mc-cube-workflow@yumedusk-beta
codex plugin list
```

确认 `mc-cube-workflow@yumedusk-beta` 已启用，显示版本 `0.7.0`。留在解压目录，运行 `codex` 开启新会话，发送：

> 使用 mc-cube-workflow:mc-cube-audit 对 samples/strip.bbmodel 和 samples/gap.bbmodel 分别执行只读几何检查。两次都指定 samples/seams.json，报告实际脚本路径、退出码、最差接缝和最大误差，不修改文件。

| 输入 | 预期结果 | 如何判读 |
| --- | --- | --- |
| `strip.bbmodel` | 退出 0，误差 0 | 三块 Cube 的两条共边均通过 |
| `gap.bbmodel` | 退出 1，`fold_2` 偏差 0.25 | 故意断开的一条边被检出，属于预期结果 |

如果两个样例都通过，先核对 `checked_seams` 是否为 2。没有声明接缝时，仅检查模型结构，不能判断共边。

## 在自己的工程中使用

在工程副本目录开启新会话。下面的文件名是占位示例。先让 Codex 确认输入是否受支持，再决定是否启动外部软件。

**从原画开始**

> 用 mc-cube-workflow:mc-character-plan 分析 reference.png，列出轮廓、角色自身左右和背面未知结构。先给出正侧背同尺度三视图方案，等我确认后再拆图，不要自动批准或上传到其他服务。

**验证发束外翘**

> 用 mc-cube-workflow:mc-cube-guide 在新目录 strand-01 生成厚度 0.5 的三段旋转 Cube 试条，长度、宽度、Z 轴绝对角度依次为 [4,2,0]、[3,1.5,25]、[2,0.75,50]。用 mc-cube-audit 核对生成的 seams.json 和图集，保留可编辑工程。

**排查动作穿模**

> 用 mc-cube-workflow:mc-native-review 检查 hero.bbmodel。我允许启动独立的 Windows Blockbench，请先向我确认程序路径。使用 joints.json 声明共边，按 120 FPS 检查全部动作，开启动态检测和剖面定位，写入新的 review-01。区分静止时已有叠层和动作新增穿模，列出骨骼、方块、峰值时间与证据图，不修复。

**测试两个动作之间的跳变**：解压目录的 `samples/loops.bbmodel` 和 `samples/loops-seams.json` 是配套样例。按 [教程 B](https://github.com/yumeDusk/mc-cube-workflow/blob/v0.7.0-beta.1/checks/START.md) 生成两个方向的过渡，比较直接硬切与混合结果。

## 功能与适用范围

以 **BBModel 5.0 的 Bedrock 逐面 UV 纯 Cube 子集**为目标，不代表兼容全部 Minecraft 模组格式。原生验收要求单张内嵌 PNG、分组骨骼和受支持的数值线性关键帧。网格、表达式、外部贴图和运行时控制器不在此流程内。结果只覆盖声明范围与采样时刻；请另做游戏内验证。

原创部分 Copyright (c) 2026 yumeDusk，采用 [MIT 许可证](LICENSE)。第三方文件保留各自版权、许可及来源。

- [设计确认](skills/mc-character-plan/SKILL.md)：提交三视稿、记录用户对具体版本的确认、关联拆图，重验快照。
- [测量与校形](skills/mc-cube-guide/SKILL.md)：量单视图截面与色板、比较投影，在新目录中生成旋转方块试条，按需用 Blender 检查。
- [模型体检](skills/mc-cube-audit/SKILL.md)：只读检查静态逐面 UV Bedrock 方块、声明的完整棱、内嵌 PNG 与限定范围修改。可直接检查已有工程。
- [原生编辑器与动画验收](skills/mc-native-review/SKILL.md)：独立启动 Windows Blockbench，另存重开、读回 Bedrock 导出、检查运动共边、动态穿模与循环速度，输出四视图和多视角动画。支持穿模剖面定位、单方块限量内收、多部件联动姿态修复与全模型复测。

[第三方许可与致谢](THIRD_PARTY_NOTICES.md) · [上游版本及摘要](third_party.json)

独立开发的非官方工具。NOT AN OFFICIAL MINECRAFT PRODUCT. NOT APPROVED BY OR ASSOCIATED WITH MOJANG OR MICROSOFT.

## 参与测试

请优先用包内折条复现，再到 [GitHub Issues](https://github.com/yumeDusk/mc-cube-workflow/issues/new/choose) 选择“问题报告”或“测试反馈与建议”。欢迎反馈成功的环境组合，以及不符合预期的误报、漏报和工作流问题。Issue 公开可见，请先去掉用户名、绝对路径、凭据及未授权素材。不要提交私人角色工程。

## 运行边界

脚本以 Python 3.11 或以上为目标。审批记录、几何与冻结范围检查只用标准库。生成试条与检查贴图需 Pillow；测量还需 NumPy 和 opencv-python-headless（已有可用 cv2 时不必重复装）。几何校形检查使用另装的 Blender 自带的 Python。原生查看与导出用另装的 Blockbench。工具不负责安装、下载权重、登录、上传或发布。

示例：在包根运行，替换大写路径参数。已有文件体检不需要出图或审批。

```text
python -IB skills/mc-cube-audit/scripts/geometry.py MODEL.bbmodel --seams SEAMS.json
python -IB skills/mc-cube-audit/scripts/atlas.py MODEL.bbmodel
```

不提供接头时可省略 --seams 及其参数，仅返回结构状态。内嵌 PNG 全透明面默认失败。技能说明给出了如何核对例外、编辑器重开和受限的局部比较。不要直接执行项目素材附带的代码。使用者须确认自己有权处理输入和分发输出；本工具不验证第三方素材权属。

## 从仓库复现原生验收

根目录是 [插件清单](plugin.json) 所在目录。可在支持该清单的宿主中加载整个目录，或直接按各技能的文档运行脚本。原生验收本身只需 Node.js 22+ 和单独安装的 Windows Blockbench 桌面版。实测环境：Node.js 24、Blockbench 5.2.4。生成下列原创铰链样例另需 Python 和 Pillow。PowerShell 示例，先将环境变量指向实际可执行文件：

```powershell
$env:BLOCKBENCH_EXE = 'C:\path\to\Blockbench.exe'
python -IB checks/sample.py out/example --mode smooth
node skills/mc-native-review/scripts/review.mjs out/example/model.bbmodel --seams out/example/seams.json --blockbench "$env:BLOCKBENCH_EXE" --out out/result --animations --expect animation.fold.lift --dynamics --fps 120 --preview --python (python -c "import sys; print(sys.executable)") --follow Strip
```

查看 out/result/report.json、clip-1-contacts.json 和 clip-1/frame.gif。样例的 3 个 Cube、2 条接缝应在 1 秒循环中保持连接，0.4 秒达到峰值。源文件不变，再跑时换一个新目录。生成样例时改用 `--mode loop` 可复现首尾重合却突然反向的失败；另有 broken、still、static 反例。只拿到发布包时，直接用自己的文件代替样例，省略样例生成步骤。

- `--dynamics` 比较静止姿态和每个采样姿态，新增穿透会失败。原有叠层单独列出，可用 `--max-growth 0.01` 等项目约定限制加深量。默认全模型；`--subject Hinge` 限定该骨骼及后代对全场景，允许重复指定不同骨骼。循环还会检查局部线性轨道斜率、世界角点速度矢量。
- `--preview --python PATH/python.exe` 需要 Pillow，生成同步正面、斜后方 GIF。可加 `--follow BONE` 跟拍局部，或加 `--ffmpeg PATH/ffmpeg.exe` 用本机 libx264 另存 MP4。去掉预览相关参数即可仅用 Node.js 和 Blockbench 验收。旧命令不会自动启用这两类新检查或预览。

原生验收限定 [BBModel 5.0](https://blockbench.net/wiki/docs/bbmodel/) 的子集。打开的是经过字段筛选的副本；不支持通用模型、外部贴图、脚本或表达式。请阅读技能中的适用范围。报告只覆盖声明项目及实际采样时刻，不是 Minecraft 运行证明。

## 从定位到复测

在验收命令中加 `--dynamics --locate --fps 120`。检查 clip-N-locations-K.png 的角色位置和峰值剖面，以及 clip-N-contacts.json 的方块 UUID。角色上的轮廓仅作定位，剖面红色才是实体交叠。命中穿模时退出码仍为 1。

仅当全部新增穿模共享一个可修改的 Cube 时，使用新目录尝试限量内收。下例中的 0.06 是每面可退让的**模型单位**示例，不是全局标准。已有共边清单时必须传入，涉及声明共边的方块不可自动修复。

```text
node skills/mc-native-review/scripts/review.mjs MODEL.bbmodel --blockbench "PATH/Blockbench.exe" --seams SEAMS.json --out NEW_DIR --animations --dynamics --fps 120 --locate --trim CUBE_UUID --limit 0.06
```

只生成副本，不修改输入。核对 repair.json 和 after/report.json 都为 ok=true，再查看 after 下的对照图。若出现裁切、悬空、贴图拉伸等视觉问题，请保留原件并人工调整。详见[适用范围和判读规则](skills/mc-native-review/SKILL.md)。

## 联动修复

多个活动部件在同一循环中相撞时，可用额外安装了 NumPy、SciPy 的 Python 联合微调骨骼轨道。下面的 Root 是共同参考骨骼，Left 和 Right 是已获准修改的子树名称。示例限额需按模型尺度确定。输入需有共边清单，所选轨道为等间隔纯旋转键；详细限制见[技能说明](skills/mc-native-review/SKILL.md)。

```text
python -IB skills/mc-native-review/scripts/coordinate.py MODEL.bbmodel --seams SEAMS.json --blockbench "PATH/Blockbench.exe" --out NEW_DIR --anchor Root --branch Left --branch Right --max-shift 0.06 --max-angle 3 --max-tip 0.12 --peak-budget 0.01 --fps 120 --preview
```

去掉 `--preview` 可免用 Pillow。姿态修复不改静态几何，先复测所选部件对全场景，再复测全模型。看 coordination.json 的 ok、candidate、motion、full_overlap 和 full_report；预览对照 comparison.gif 上排为原版，下排为候选。新增穿模清零不代表原有叠层消失。任何一步失败都不要使用中间产物替换原件。

## 多动作与跨角色回归

同一工程的 1 至 8 段循环可直接使用上面的命令。多动作模式共享各活动根的起始校正量，各段分别保留节奏，逐段验收摆幅、轨迹、共边与接触。可追加 `--chain ChainRoot` 检查直链骨骼之间的持续叠接；这不等于验证共边。查看 coordination.json 的 clips 和每段独立的对照图。所有动作必须通过。

对两个或更多不同角色分别完成联动修复后，传入各自使用当前版本生成的结果目录。命令核对摘要并从原生采样记录重新计算指标，不会修改模型或启动编辑器。

```text
python -IB skills/mc-native-review/scripts/regression.py RESULT_A RESULT_B --out NEW_SUMMARY.json
```

该命令拒绝相同输入摘要或相同局部方块布局。它不能识别角色身份，请选择结构确实不同的工程。不要把测试用角色、动作或输出目录加入分发包。

## 动作切换与混合

针对同一模型的 2 至 5 段循环，生成所有有向切换的独立过渡片段。原模型、几何和已有动作不变。先看直接硬切的跳变，再检查每段过渡两端的骨骼位姿、速度，以及混合途中的穿模、共边和速度突变。

```text
node skills/mc-native-review/scripts/review.mjs MODEL.bbmodel --seams SEAMS.json --blockbench "PATH/Blockbench.exe" --out NEW_DIR --blend 0.55 --phase 0 --peak-budget 0.01 --preview --python "PATH/python.exe"
```

可加 `--chain ChainRoot`，或省略预览参数。要求 transitions.json 和 full/report.json 均通过。查看 full/tour/frame.gif 连续预览。按 transitions.json 的 routes 接入：来源播到 exit，播放指定过渡，结束后从目标动作的 enter 秒继续，不能重播目标开头。示例在循环末尾切换，目标从 0.55 秒接手。另选相位须在新目录重新生成并验收，不能把单一过渡用于任意时刻。轨道限制、阈值和可验证范围见[技能说明](skills/mc-native-review/SKILL.md)。

## 开发与打包

以下命令仅在源码仓库根目录运行。请准备 Python 3.11+、Pillow、NumPy、SciPy、opencv-python-headless 和 Node.js，设置前述 BLOCKBENCH_EXE 后再运行完整测试；不设置时跳过桌面集成项。preview.py 只构建插件本体，beta.py 另加兼容清单、本地市场、教程和原创测试样例。每次生成的样例具有新的 UUID，因此请用发布页校验值核对下载文件，而非本地重新构建的包。

```text
python -IB -m unittest discover -s checks
python -IB checks/preview.py --out mc-cube-workflow-0.7.0.zip
python -IB checks/beta.py --out MC-Cube-Workflow-v0.7.0-Beta1.zip
```

打包前按 checks/reviewed.json 检查 SHA-256、许可、致谢与上游快照。变更后逐项复核再更新对应摘要；请勿在 skills 和 LICENSES 内放入测试输出或缓存。打包器不覆盖已有文件，也不执行上传。需要独立复核上游时，在仓库之外准备 third_party.json 所列提交的三个 Git 裸库，分别命名 forge.git、blender.git、art.git，运行 `python -IB checks/upstream.py --refs DIRECTORY`。
