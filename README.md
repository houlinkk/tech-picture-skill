# figforge — 科研示意图编译器（使用与方法说明）

`SKILL.md` 面向执行任务的 Agent；本文件面向使用者和评审：说明方法、边界、创新点、如何独立复核，以及已知限制。

## 1. 它解决什么问题

科研示意图的失败高度集中，且都可机械检出：

| 失败形态 | 本工具的处理 |
|---|---|
| 抑制画成激活、上下游颠倒 | 动词→语义表 + `direction_conflict` 校验，标记由语义决定而非手绘 |
| 图里出现材料中没有的基因名、浓度、时间点 | 标签与数值逐条回查原文，未命中的点名列出（`label_grounding`） |
| 包含关系画成并列 | 房室用 `regions` 成带、复合物用 `groups` 围框，二者都不产生并列层级 |
| 图例与数据表对不上 | 图例项与配色由数据表 `series` 生成，数量恒等 |
| 只有位图、改一个字要重画 | SVG 分层 + 文字保留为 `<text>`，结构存在 spec 里 |
| 导出不合规 | 字号/线宽/DPI/字体嵌入/矢量性逐项检查，并如实报告色彩空间 |

核心做法：**把"画图"变成"编译"**。人/Agent 只负责把材料读成结构化 spec（实体、关系、数据映射、来源），布局、渲染、导出与检查由确定性代码完成。这样每张图都能重跑、能 diff、能追到原文行号。

## 2. 方法

四层，彼此可独立替换：

1. **抽取层**（`ingest`）：扫描 `case.json` 引用的材料与 `/input`，正则抽实体候选与"A 动词 B"三元组，输出带 `file:L行号` 与原文片段的草稿。抽取结果是**线索**，不是结论。
2. **语法层**（`graph`）：把动词映射到 7 类语义（激活/抑制/催化/流程/时序/结合/包含），决定线型与终点标记；由此把"极性"与"方向"从绘图动作变成数据属性。
3. **布局层**（`graph` / `chartdata`）：最长路径分层 + 重心排序 + 尺寸感知间距；多入边按槽位分散锚点；跳层关系走侧通道；房室按声明顺序成带。数据图从表驱动。
4. **审计层**（`audit`）：几何（重叠、穿框、溢出、交叉）、语义（接地、来源、关系合法性）、导出（DPI、字体嵌入、矢量性、图层、单位）三类检查，统一输出 `pass/warn/fail`。

确定性：无随机数、无时间戳进入几何；同一 spec 重复运行得到字节一致的 SVG，便于复核"改动是否只影响了声称改动的地方"。

## 3. 与现有工具的边界

| 工具 | 差异 |
|---|---|
| Illustrator / Inkscape | 它们是编辑器，不读材料、不做语义校验。本工具产出的 SVG 正是给它们继续编辑的输入。 |
| BioRender 等图标库 | 提供预制元件与美术资产；本工具不生成插画，只保证实体关系与导出合规。 |
| Graphviz / mermaid | 通用图布局，不区分"激活/抑制"的标记语义，不检查图例与数据一致性，不做期刊导出审计，也不回溯原文。 |
| 通用文生图模型 | 像素级生成，实体与数值不可控；本工具的输出由 spec 唯一决定。 |

不适合：需要艺术化表达、3D 结构渲染、显微图像处理的任务。

## 4. 创新点（可逐条验证）

1. **关系语法带冲突检测**：`verb` 与 `kind` 不一致时报错，而不是默默按其中一个画。（`graph.direction_conflict`，检查项 `relation_kinds`）
2. **标签接地闸门**：实体名、关系动词、数值逐条在材料中回查，未命中列出并写入 `uncertainty`；`strict_grounding` 可升级为阻断。（`audit.ground_spec`，检查项 `label_grounding` / `number_grounding`）
3. **语义感知布局**：房室成带、纯源节点贴近其靶点、多入边分散锚点、跳层关系绕侧通道——四项都是为"机制图读起来对不对"服务，而非只求不重叠。
4. **数据驱动图例**：图例、配色、刻度、数值标签全部由表生成，改表即重绘，杜绝图例与数据错配。
5. **导出前合规审计 + 源保持编辑**：编辑以操作日志形式作用于 spec（`relabel/retype/add_node/...`），记录前后值；渲染结果同步更新，SVG 图层与 live text 不变。
6. **外部 SVG 保真导入**（v1.1）：`ingest-svg` 把现成图稿的 `<rect>/<ellipse>/<circle>` 抽成带坐标的节点、宽幅面板抽成 `regions`，走固定坐标布局；改标签/颜色/线型不改变几何，关系方向与极性**不推断**、逐条标 `modulate` 待原文确认。
7. **环境能力探针**（v1.1）：`doctor` 一次返回 PDF 抽取器、渲染后端、字体、导出能力的有无，避免执行中逐个撞失败。

## 5. 公平对照协议（供独立复核）

平台已固定"基础 Agent vs 加载本 Skill"的对照。若需自行复现，请控制以下条件，并只报告实际采集到的数值：

- **同输入**：同一份 `case.json`、同一材料目录；
- **同画布与导出参数**：同一 preset、`--width-mm`、`--dpi`、`--formats`；
- **同模型与预算**：同一模型、同样的请求数与时限；
- **同评分口径**：同一份检查清单与同一判定规则（`check_report.json` 的 `checks[].status`）。

建议记录的指标（均为可复算的离散量，不依赖主观打分）：

| 指标 | 采集方式 |
|---|---|
| 检查通过率 | `check_report.json.summary.counts` |
| 接地违规数 | `result.json.sources.grounding.labels_not_found` 长度 |
| 关系极性错误数 | 逐条比对 `elements/relations` 与原文，人工或 LLM Judge |
| 返工轮次 | 从材料到定稿之间的 `build` 次数 |
| 耗时 | 首次 `build` 墙钟时间 |

本仓库不含任何对照结果数据；不要在缺少实测的情况下引用提升幅度。

## 6. 依赖与安装

- Python ≥ 3.9；
- 必需：无第三方依赖即可产出 SVG；
- 建议：`matplotlib`（PDF/PNG 矢量渲染与字体嵌入）、`Pillow`（位图 DPI 校验）、`numpy`（matplotlib 依赖）；
- 可选：`cairosvg`（matplotlib 不可用时的位图/PDF 回退）、`pypdf` 或 `PyMuPDF`（PDF 文本抽取，缺失时用 `pdftotext`）。

字体：优先 Arial/Helvetica；缺失时回退 DejaVu Sans，`check_report.json.font` 记录实际解析结果。

## 7. 文件清单

```
SKILL.md                      Agent 执行说明（触发条件、流程、检查 → 修法）
README.md                     本文件：方法、边界、创新点、对照协议
GITHUB_URL.txt                公开作品链接
scripts/figforge.py           CLI：doctor / draft / build / edit / compose / ingest-svg / check / selftest / demo
scripts/figforge/scene.py     图元、文字度量、SVG 写出、matplotlib 导出、合成
scripts/figforge/graph.py     关系语法、分层布局、固定坐标布局、长边绕行、节点图渲染
scripts/figforge/chartdata.py 数据表读取与图表渲染
scripts/figforge/audit.py     接地、几何、导出三类检查
scripts/figforge/ingest.py    case 读取、草稿生成、SVG 导入、编辑操作
references/spec-schema.md     spec 全字段
references/relation-grammar.md 动词表与方向判定
references/export-presets.md  期刊参数与导出约定
references/checks-and-fixes.md 检查项目录与修法
examples/example-spec.json    合成示例输入（明确标注为示意）
examples/output/              示例产物（SVG/检查报告/result.json；位图与 PDF 由 build 现场生成）
```

目录内只保留 UTF-8 文本资源：`figure.png`/`figure.pdf`/`figure.tiff` 属于运行产物，按题目运行契约不入库。

## 8. 限制

- **不做统计**：显著性、误差传播、拟合优度不在范围内；图表只忠实呈现给定数值。
- **不做美术**：无插画、无 3D、无照片处理；节点以几何形状与配色区分。
- **接地是字符串级**：同义词、跨语言改写会被判为"未命中"，需人工确认；这是保守策略，目的是让可疑项暴露而非隐藏。
- **布局是启发式**：节点数超过约 25 个或关系密度很高时，交叉数与图幅会上升，需要人工拆分面板或插入中间实体。
- **CMYK 转换不在工具内**：导出为 sRGB，需按出版社 ICC 另行转换。
- **PDF 回退路径**：matplotlib 缺失时用 cairosvg，字体可能被转曲，`pdf_fonts_embedded` 会如实报 warn。

## 9. 复现

```bash
python scripts/figforge.py doctor                    # 一次返回环境能力（后端/字体/PDF 抽取器）
python scripts/figforge.py selftest                 # 机制图 / 数据图 / 编辑 三条链路
python scripts/figforge.py demo --out /tmp/demo      # 合成示例，标注为示意
python scripts/figforge.py check --out /tmp/demo     # 复述检查摘要
```

`selftest` 的三个场景都应在 `checks.counts.fail == 0` 下通过；任一失败即为环境或代码回归。
