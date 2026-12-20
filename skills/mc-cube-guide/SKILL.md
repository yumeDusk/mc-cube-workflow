---
name: mc-cube-guide
description: 对已确认的角色视图取色、量截面，用 Blender 复核外形，生成可编辑的旋转 Cube 共边试条。适合校形、外翘或斜收可行性试验；不自动生成整只角色或游戏包。
---

新角色先确认作者选择的三视稿和拆图；用 mc-character-plan 管理的项目需先通过其 check。纯技术试条无需人物素材。已有工程局部返修以指定的只读副本和可改部位为准。下列路径相对本技能目录。只在作者项目中写新目录。

## 读图和校形

可选参考：[造型比例提示](references/anime-proportion.md)。具体比例按批准稿。每个视图保留相同标尺、原点和足底，另记侧视朝向。角色面向世界 -Y、Z 向上时，正视图水平为 +X；背视图反向，侧视由朝向决定。标记头顶、眼角、肩、腰、膝、足底和局部外翘极值。眼部、反光及细小空隙必须人工确认，不自动调用检测网络。

使用 `python -IB scripts/measure.py VIEW.png [--mask MASK.png] [--compare RENDER.png]` 量单视图。可用透明底，或给同尺寸白前景黑背景的灰度图。用透明度和亮度 128 分界。输出原图 bbox（右、下不包含）、截面和 Lab 聚类主色。截面高度按裁框由下至上归一，横坐标相对裁框左端，区间含两端，单像素缺口会合并。不要用调色板删掉小面积特征。比较图要同机位同尺寸透明底，不重新缩放对齐。IoU 只反映投影，不证明体积正确。

确定截面后用 Blender 在副本里先搭承重体，再排前后层。用正交相机锁定比例，比较正侧背和内弧斜视。把模型尺度、轴变换、枢轴记录到项目。发束的根、转折、最外点和窄端分别量。内弧用长面覆盖，在窄端反向拼接前验证端面遮挡，不以透明贴图冒充几何。

可选：用另装的 Blender 对可信副本执行以下几何检查。不要启用文件脚本，不覆盖场景。若当前终端无法读取 Blender 输出，不能据退出码认定通过。

```text
blender --background --factory-startup --disable-autoexec FILE.blend --python-exit-code 3 --python ABSOLUTE_PATH_TO_QA -- --objects NAME1 NAME2 --profile render
```

将 ABSOLUTE_PATH_TO_QA 替换为 [qa_check.py](scripts/blender_qa/qa_check.py) 的绝对路径，NAME1 NAME2 替换为目标对象名。查看 JSON 中的 pass、errors、warnings、skipped；ok 只指工具运行。共面重叠须单列，不能用共边通过抵消。

## 验证折面

准备独立配方文件，例如：

```json
{"thickness":0.5,"segments":[[4,2,0],[3,1.5,25],[2,0.75,50]]}
```

运行 `python -IB scripts/fold.py RECIPE.json NEW_DIR`，生成 sample.bbmodel 和 seams.json。每段依次为长度、宽度、绕 Z 的绝对角度，长度与厚度按模型单位。2 至 64 段，尺寸 0.001 至 64，角度在 ±180° 内单向严格变化，总转角不超过 90°。沿局部 +X 展开，以恒定 Z 厚度共用完整棱，六面用诊断色区分。试条仅验证一个平面转弯，不会拟合任意截面；共边不代表实体封闭或内侧无缝。

让 mc-cube-audit 检查结构、接头和贴图。再在 Blockbench 打开副本观察内弧、末端、两个斜角。回装时由**实际保存并重开**的 Cube 角点恢复六面体，复制原件材质用于控制变量；另用编辑器原贴图检查像素。两组结果分开说明。
