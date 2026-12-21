# 第三方许可与致谢

MC Cube Workflow · [原创部分 MIT](LICENSE) · Copyright (c) 2026 yumeDusk

以下列的是本包**实际包含**的第三方代码和文档。感谢三组维护者公开其工作。各上游的版权、许可条件和免责条款分别保留在随包的 LICENSES 文件中；致谢不替代许可正文，也不代表上游支持或担保本项目。分发或拆分这些文件时，请一并保留适用的版权及完整许可文本。[逐项来源、固定提交与 SHA-256](third_party.json)

## Forge3D

Copyright (c) 2026 quasar2333

感谢 quasar2333 的参考图测量工具。[上游源文件](https://github.com/quasar2333/forge3d/blob/6f407be4fc87287c21b1034d2d0f4a794daab45e/forge3d/scripts/forge3d/refs.py) · [MIT 全文](LICENSES/forge-MIT.txt)

包含 [forge_sections.py](skills/mc-cube-guide/scripts/forge_sections.py)。从上述文件提取 _runs、row_runs 和 palette_of，函数体不变，重列必要导入。未包含原启动器、自动下载、检测权重、演示角色或其他素材。

## Blender Agent Skills

Copyright (c) 2026 EL4CTEO

感谢 EL4CTEO 维护的 Blender 几何质量检查工具。[上游目录](https://github.com/EL4CTEO/blender-skills/tree/164b01d081a3a45920402b527c0dddb4b02a3b14/skills/blender-asset-qa/scripts) · [MIT 全文](LICENSES/blender-MIT.txt)

原样包含 [qa_check.py](skills/mc-cube-guide/scripts/blender_qa/qa_check.py) 和 [_bpyx.py](skills/mc-cube-guide/scripts/blender_qa/_bpyx.py)，仅改变存放目录。未包含 Blender、bpy、MCP 服务器或本地改版启动器。

## Blender Skills

Copyright (c) 2026 blender-skills contributors

感谢 arjun988 与 blender-skills 贡献者提供造型比例参考。[上游文件](https://github.com/arjun988/blender-skills/blob/7b6c2b12b00c9774d4e504f785db32ce9761f250/.claude/skills/anime-style/references/anime-proportion.md) · [MIT 全文](LICENSES/art-MIT.txt)

原样包含 [anime-proportion.md](skills/mc-cube-guide/references/anime-proportion.md)，仅改变存放目录。该说明不是固定建模规则。

## 另行提供的环境

感谢 Python、Pillow、NumPy、SciPy、OpenCV、Blender、Node.js、Blockbench 和可选的 FFmpeg、x264 的维护者。它们及其运行库由使用者另行取得，并未打入本包。原生验收脚本独立实现，通过本机独立启动的 Blockbench 调用编辑器接口，不包含编辑器或第三方自动化插件代码。图像生成由宿主按使用者的权限提供，也可只使用已有图稿。包内不含模型权重、原画、人设、项目模型、游戏、模组、字体或软件安装器。

这是独立工具，与上述项目及 Mojang、Microsoft、OpenAI 均无官方隶属关系。NOT AN OFFICIAL MINECRAFT PRODUCT. NOT APPROVED BY OR ASSOCIATED WITH MOJANG OR MICROSOFT.

本页仅处理第三方材料。项目许可不授予任何角色、品牌或输入素材的权利。
