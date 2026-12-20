---
name: mc-cube-audit
description: 只读检查 Bedrock 逐面贴图 BBModel 的旋转方块层级、真实共边、PNG 透明覆盖及局部修改边界；用于交付前验收或排查。不是动画或游戏测试。
---

以用户指定的磁盘文件为准，不执行模型附带的脚本、纹理路径或网址。所有命令路径相对本技能目录。先保留基线，不修写原件。把输出中的模型 SHA-256 绑定到本次记录，任一项文件变更均重验。

- [几何](scripts/geometry.py)：`python -IB scripts/geometry.py MODEL [--max-cubes N] [--seams FILE]`。仅支持静态、可见、可导出、六面逐面 UV 的正尺寸 Bedrock Cube，拒绝非零膨胀和额外变换。检查 UUID 引用、组链、方块及预算。未提供声明时 seams_ok=null，不得报告共边通过。
- 完整棱声明格式见下例。a、b 换成不同 Cube 的 UUID。角号 0 至 7，以 bit 0、1、2 选择 X、Y、Z 的 from 或 to，真实边只变化一位。旋转先本体再逐级父组。容差为模型单位，须大于 0 且不超过 0.0001。可选顶层 model_sha256 和每条的 expected_edge（两个三维世界坐标）。不得为迁就结果擅改声明、容差或删除落空的接头。
- [图集](scripts/atlas.py)：`python -IB scripts/atlas.py MODEL [--allow-empty FILE]`。只查内嵌单帧 PNG，检测绑定、逻辑 UV 边界和全透明面。部分透明像素不会触发全透明警报。仅经人工确认后可提供形如 `{"model_sha256":"完整摘要","empty_faces":[{"cube":"完整 UUID","face":"west"}]}` 的文件；禁止根据失败结果自动生成豁免。
- [局部范围](scripts/scope.py)：`python -IB scripts/scope.py BASELINE EDITED [--allow CUBE_UUID]`。每个准许修改的已有方块单独给一次 --allow。其余元素、元素顺序、层级、整份贴图和项目字段都锁定。新增、删除或图集重排不在该模式内。范围检查不代替内容检查。

```json
{"rotation_order":"ZYX","tolerance":0.00001,"seams":[{"id":"hinge-1","a":"first","b":"second","edge_a":[1,5],"edge_b":[0,4]}]}
```

以退出码和 JSON 的 ok、errors、warnings 同时判读。缺依赖、格式不支持、未做原生重开、未实际运行游戏均单列。对非零退出、断边或透明异常先指出对象和证据，不自动修改。共边只验证给出的静态端点。检查上下文遮挡、斜视开口、共面闪烁、动作和半透明排序需要实景证据。

原生复核：仅按用户意图用另装 Blockbench 打开副本，核对引用、正侧背与斜视，另存再重开；使用目标格式原生导出、读回后再说已导出。需要 Windows 自动复核或动作采样时使用 mc-native-review。无授权或无编辑器时停在文件报告。不得把截图、文件通过或生成图当作游戏内验收。
