# 成品核对与来源记录

按[绘图入口](MODULE.md)和所选图种复核。先查读数和含义，再检查文件。以下工具只检查明确提供的内容，不替用户改图、改风格或启动全文定稿。命令在技能根运行，示例路径和数值换成本轮实际值。

## 统计表达

- **缺失与插补。** 区分原始观测、人工遮挡的真值、真实缺失、删失和排除项。绘图前保留完整时间索引，缺口留空。插值或模型估计另用可辨的线型并标明范围。热力图区分零值、缺测与超出色标范围的值。
- **重复观测。** 说明样本量、统计单位、中心量和区间定义。标准差、标准误、置信区间与分位带各有用途。同一序列的重叠窗口通常相关，按研究设计确定配对、分组或分块重采样单位，记录随机种子。没有可信的区间估计时不要补画误差条。
- **变换与尺度。** 记录筛选、分箱边界、平滑窗口及归一化基准。结论依赖这些选择时复核敏感性。发散色带须有明确的中心值，跨面板保持同义。若圆面积表示数值，按面积映射。用双轴时标明各自单位，先考虑分面。
- **交付。** 按最终刊印宽度查看图例、细线、灰度、标注及裁边。面向网页时按需提供替代文本、可访问的数据表和静态稿。技术插图另按[原生对象和导出](concept-pptx/references/pptx-native.md)核对可编辑性、字形与栅格化。

## 检查色板和文件

```sh
python -B 02-figures/scripts/check_figure.py palette 565656 58585B --background FFFFFF
python -B 02-figures/scripts/check_figure.py inspect plot.png --width-mm 86
python -B 02-figures/scripts/check_figure.py inspect plot.eps
```

- `palette` 对提供的不透明 sRGB 色值计算背景对比度及两两 CIE L* 明度差。低于 `--min-contrast 3` 或 `--gray-gap 10` 时提示复核。阈值仅用于筛查。应按实际底色分别检查文字、线条和填充，结合标记与纹理判断。透明叠色、色觉差异和真实打印效果仍需看成品。
- `inspect` 输出 JSON。PNG、JPEG、TIFF 用 Pillow 读取首帧尺寸、通道、实际透明像素和文件标称 DPI。按等比放置的宽度计算有效 DPI，即像素宽 × 25.4 ÷ 成品宽度（毫米）。未给成品宽度时不推定有效 DPI。
- SVG 读取显式长度并提示文字和图像元素。EPS 仅读边界框。PDF 用 pypdf 读取页数、第一页裁切尺寸及字体和图像资源线索。不会测出矢量容器中每张位图的分辨率，不能确认所有字形可检索。字体、透明效果、页面实际缩放仍须复核。
- 使用 Python 3.11+，其余命令只需标准库。检查单个文件限 256 MiB，位图限 8000 万像素。仅处理获准且可信的本地文件。工具错误返回 2。明确了目标会刊和投稿阶段时，按[投稿要求核对](../04-typesetting/references/venue-check.md)比对。

## 记录与重验

需要复现或交接时，在项目已有的私人工作目录保存清单。用项目根作为 `--root`，其余文件名均相对此根。清单父目录须已存在。以下命令只新建指定清单，重验只读。

```sh
python -B 02-figures/scripts/check_figure.py record working/figure.json --root "<项目根>" --figure figures/plot.eps --data data/summary.csv --script scripts/plot.py --style "<风格名>" --version "<版本>"
python -B 02-figures/scripts/check_figure.py verify working/figure.json --root "<项目根>"
```

文件参数可重复。`--figure` 指成品，`--source` 可指手调 PPTX、处理说明或环境锁文件，`--style-file` 可指项目内已有的风格配置。只传实际存在的材料。实验编号用 `--run`，临时风格不强行登记。项目外的个人库只记必要的编号和版本，不复制原库。清单含相对路径和 SHA-256，拒绝越界路径和覆盖。不得随论文自动外发。

`verify` 逐文件比对，未变返回 0，变化或缺失返回 1。标识和版本由调用者提供，只有列入清单的文件参与哈希核验。仍要对照可信的原清单核对来源、处理步骤及数据到图中读数的映射。合成测试运行 `python -B 02-figures/scripts/test_check_figure.py`。
