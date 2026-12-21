# MC Cube Workflow | Codex 小范围内测

yumeDusk · 原创部分与折条样例采用 MIT。插件版本见 plugins/mc-cube-workflow/plugin.json。
这是本地 Codex 插件，不是 Blockbench 扩展或 MC 模组。无需角色素材，不会自动交付完整角色。请在允许安装本地插件的环境测试。

## 安装

完整解压到独立的、可长期保留的短路径（包含 .agents 目录），在本文件所在目录打开 PowerShell。
先确认 codex plugin --help 有 marketplace 和 add，再执行：

```powershell
codex plugin marketplace add .
codex plugin add mc-cube-workflow@yumedusk-beta
codex plugin list
```

这些命令会登记本地来源并安装到当前 Codex 用户配置。若已有同名来源或另一版插件，请先检查版本和来源，不要覆盖他人的安装。以新开的 Codex CLI 会话测试，工作目录为本文件所在目录。技能共四个：mc-character-plan、mc-cube-guide、mc-cube-audit、mc-native-review。若无法找到技能，请记录错误，不要把直接运行源码算作插件调用成功。

## A. 首次测试（仅 Python 3.11+ 标准库）

在新会话发送：

> 使用 mc-cube-workflow 插件的 mc-cube-audit，分别对 samples/strip.bbmodel 和 samples/gap.bbmodel 执行只读几何检查，两次都指定 samples/seams.json。仅运行 geometry.py，告诉我实际调用路径、退出码、方块数、异常接缝和偏差。不要修改或修复文件。

两个模型都是 3 个方块、2 处声明接缝。strip 应通过；gap 应失败，只有 fold_2 断开，偏差 0.25。两个都通过，或缺少接缝结果，都请反馈。
需要区分安装故障与脚本故障时，可在解压根目录直接运行：

```powershell
python -IB plugins/mc-cube-workflow/skills/mc-cube-audit/scripts/geometry.py samples/strip.bbmodel --seams samples/seams.json
python -IB plugins/mc-cube-workflow/skills/mc-cube-audit/scripts/geometry.py samples/gap.bbmodel --seams samples/seams.json
```

## B. 可选：双向过渡

仅 Windows 桌面，另需 Node.js 22+ 和已安装的 Blockbench（测试版本 5.2.4）。确认允许启动独立编辑器，将下方 EXE 路径改成自己的，再发送：

> 用 mc-cube-workflow 的 mc-native-review，在独立 Blockbench 中验收 samples/loops.bbmodel，指定 samples/loops-seams.json、--blend 0.55，编辑器路径为 C:\实际目录\Blockbench.exe。不要开预览，不改原件。输出到新的 result-01 目录，列出硬切与混合的差别及两份验收报告的结论。

预期：直接硬切有跳变。生成两个方向的过渡，transitions.json 和 full/report.json 的 ok 均为 true。重测换新目录。通过不代表已在游戏内运行。
更多依赖、支持的 BBModel 5.0 Bedrock 子集及第三方声明见 [插件说明](plugins/mc-cube-workflow/README.md)。

## 反馈给发包人

- 插件版本 / 系统 / codex --version / Python 版本：
- 可选：Node.js / Blockbench 版本：
- 安装、技能发现、A、B 各自通过 / 失败 / 未测：
- 首个失败步骤、实际提示词、预期与实际、退出码和相关错误摘录：
- 能否重复、使用中最费解的一步：

请手动发送反馈，先删除用户名、绝对路径、密钥等隐私信息。不要附上个人配置或无权分享的模型。样例不要求登录额外服务；使用 Codex 对话仍按自己的账号和工作区策略处理。

## 退出内测

仅当以下插件与来源是本次新增时，运行：

```powershell
codex plugin remove mc-cube-workflow@yumedusk-beta
codex plugin marketplace remove yumedusk-beta
```

开新会话确认已移除，再自行清理解压目录与测试输出。
