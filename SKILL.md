---
name: scientific-figure-forge
description: 把科研材料（论文正文、笔记、数据表、草图说明）转成可编辑、可核验的科研示意图、机制图、流程图或数据图，并同时产出期刊级导出件与来源记录。当任务要求"画机制图/通路图/流程图/示意图""改一张图但保留可编辑源文件""按数据表重绘图例""导出 300–600 dpi 的 SVG/PDF/TIFF"，或需要在图里标注每个实体与关系的原文出处时使用。触发词：机制图、通路图、流程示意图、科研示意图、figure、schematic、pathway diagram、editable source、journal export、graphical abstract。
---

# 科研示意图生成与编辑（figforge）

本 Skill 把"读材料 → 建实体关系 → 排版 → 渲染 → 自查 → 交付"做成一条可重复执行的流水线。图不是画出来的，是**编译**出来的：你写一份结构化 spec（实体、关系、数据映射），`figforge` 负责布局、矢量渲染、导出与检查。因此每个元素都能追到来源，改一个标签只需改 spec 再重跑。

**最快路径（3 条命令）**：

```bash
python /skills/weekly-skill/scripts/figforge.py draft --case /input/case.json --out /app/work/spec.draft.json   # 1 读材料
# 手工把 spec.draft.json 整理成 spec.json：确认实体、关系方向/极性、补 source
python /skills/weekly-skill/scripts/figforge.py build --case /input/case.json --spec /app/work/spec.json --out /app/output --formats svg,png,pdf --dpi 600   # 2 出图
# 看 build 输出的 fails/warns，按第 5 节改 spec 重跑，不要改生成的 SVG
```

核心原则：**每个实体、每条关系的方向与极性、每个数值，都必须回到材料原文核对**。材料里没有的名称/浓度/时间点/单位，一律不写进 spec。

## 1. 何时使用

使用：任务给出科研材料（正文、PDF、笔记、CSV/TSV 数据表），要求产出机制图、结构关系图、实验流程图、数据图，或要求修改既有图稿并保留可编辑源文件与合规导出件。

不使用：统计检验与数值计算、海报封面版式、艺术插画、图像美化、论文正文写作。遇到这类要求，说明超出范围，不要用本 Skill 硬做。

## 2. 运行契约

| 项 | 位置 |
|---|---|
| 原始输入 | `/input/case.json` 与 `/input/task.md`；材料通常在同目录或 `materials/` |
| 工作目录 | `/app/work`（中间产物、草稿 spec） |
| 交付目录 | `/app/output`（图稿、导出件、`result.json`、`preview.png`） |
| 入口脚本 | `/skills/weekly-skill/scripts/figforge.py`（绝对路径） |

**入口路径（权威）**：本 Skill 由评测方安装到 `/skills/weekly-skill`，入口脚本的绝对路径是 `/skills/weekly-skill/scripts/figforge.py`。所有命令**直接用这个绝对路径**，不要定义 shell 变量、不要 cd、不要在命令之间依赖状态：

```bash
python /skills/weekly-skill/scripts/figforge.py draft --case /input/case.json --out /app/work/spec.draft.json
```

若该路径不存在（安装位置不同），用 `find /skills -name figforge.py` 定位一次，然后把找到的**绝对路径逐字写进后续每一条命令**。若两条路径都找不到，**停下来报告缺依赖**，不要手搓 SVG 冒充工具输出。

预算：64 次模型请求、900 秒、单次响应 16k tokens。默认路径只需 3 次工具调用（草拟 → 写 spec → 出图），不要用大模型反复"重画"来试错。

## 3. 标准流程

### 第 1 步 读材料，不猜内容

```bash
python /skills/weekly-skill/scripts/figforge.py draft --case /input/case.json --out /app/work/spec.draft.json
```

`draft` 会扫描 `case.json` 引用的文件与 `/input` 目录，输出：

- `_candidates.entities`：出现频次最高的实体候选，每条带 `file:L行号` 与原文片段；
- `_candidates.triples`：正则抽出的"A 动词 B"三元组，附动词、行号、片段；
- `nodes` / `edges`：可直接使用的骨架（每条已带 `source`）。

**判据**：候选是线索，不是结论。每条边都要回到 `quote` 所在行确认方向（谁作用于谁）与极性（激活/抑制）。材料里没有的基因名、浓度、时间点、单位一律不写进 spec。

### 第 2 步 写 spec

把 `/app/work/spec.draft.json` 整理成 `/app/work/spec.json`：确认或改写 `kind`、补齐 `source`、按需加 `regions`（分区）与 `label`（边长注释）。字段全表见 `references/spec-schema.md`。最小可用骨架：

```json
{
  "case_id": "<case.json 的 case_id>",
  "title": "图题（编辑性文字，可自拟）",
  "figure": {"type": "mechanism"},
  "nodes": [
    {"id": "egfr", "label": "EGFR", "kind": "process", "source": "notes.md:L3"}
  ],
  "edges": [
    {"src": "egfr", "dst": "ras", "verb": "activates", "kind": "activate", "source": "notes.md:L3"}
  ],
  "regions": [
    {"id": "membrane", "label": "Plasma membrane", "members": ["egfr"]}
  ]
}
```

写 spec 的三条硬规则：

1. `kind` 必须与 `verb` 一致（`inhibits` 不能配 `activate`）。写错会被 `direction_conflict` 报出来。
2. 每个 `node`/`edge` 都要有 `source`，格式 `文件名:L行号`，能顺带写 `quote` 更好。
3. 数值与单位只写材料里出现过的字符串（如 `1 µM, 24 h`）；图内不新造数字。

### 第 3 步 出图与自查

```bash
python /skills/weekly-skill/scripts/figforge.py build \
  --case /input/case.json --spec /app/work/spec.json \
  --out /app/output --formats svg,png,pdf,tiff --dpi 600 --preset nature
```

产物：`figure.svg`（分层、文字可编辑）、`figure.png`、`figure.pdf`、`figure.tiff`、`preview.png`（人工检查用）、`spec.normalized.json`、`check_report.json`、`result.json`。

命令会打印 `checks.counts / fails / warns / labels_not_in_source`。**先看 `fails`，再看 `warns`**，按第 5 节的对照表改 spec 后重跑，不要改生成的 SVG。

### 第 4 步 数据图（有数据表时）

若案例给的是数据表并要画柱/线/散点：

```json
{
  "figure": {"type": "chart"},
  "chart": {
    "kind": "bar", "table": "materials/measurements.csv",
    "x_field": "condition", "series_field": "group",
    "value_field": "pERK_percent", "error_field": "error",
    "y_label": "pERK", "unit": "% of control", "x_label": "Condition", "panel": "A"
  }
}
```

图例项与配色由表里的 `series` 取值生成，二者数量恒等；改表重跑即同步，不会出现"图例 3 项、柱子 4 色"。

### 第 5 步 修改与多面板

改图不重画，改 spec：

```bash
python /skills/weekly-skill/scripts/figforge.py edit --spec /app/work/spec.json --ops /app/work/ops.json --out /app/output
```

```json
{"ops": [
  {"op": "relabel", "id": "erk", "label": "ERK1/2"},
  {"op": "retype", "src": "spry2", "dst": "raf", "kind": "inhibit"},
  {"op": "add_node", "node": {"id": "dusp6", "label": "DUSP6", "kind": "process", "source": "notes.md:L9"}},
  {"op": "set", "path": "title", "value": "新图题"}
]}
```

`edit_log.json` 记录每条操作的前后值。注意：改出的新名称若在材料中找不到，`labels_not_in_source` 会点名——这正是需要人工确认的地方，不要忽略。

多面板（A/B 子图）：

```bash
python /skills/weekly-skill/scripts/figforge.py compose --specs p1.json p2.json --layout horizontal \
  --out /app/output --formats svg,png,pdf --dpi 600 --case /input/case.json
```

### 修改已有图稿

当案例给出现成图稿、要求改动时，仍走标准流程：读材料 → `draft` 抽实体关系 → 写 spec → `build` 出**新的可编辑 SVG/PDF/PNG**。这样交付的是从材料推导、可继续编辑的源文件，而不是在原位图上涂改。可选工具 `ingest-svg`（见 `references/spec-schema.md`）只在原图几何必须逐点保留时才用，且导入后必须逐条回原文确认关系方向与极性。

## 4. 关系语法（决定图对不对）

| kind | 含义 | 画法 | 典型动词 |
|---|---|---|---|
| `activate` | 激活、促进、上调 | 实线 + 实心三角箭头 | activates, promotes, induces, 激活, 促进 |
| `inhibit` | 抑制、阻断、下调 | 实线 + 平头短杠 | inhibits, suppresses, blocks, 抑制, 阻断 |
| `catalyze` | 催化、磷酸化 | 实线 + 空心圆 + 箭头 | phosphorylates, cleaves, 催化 |
| `flow` | 流程推进、转化 | 实线 + 箭头 | leads to, produces, 生成, 转化为 |
| `temporal` | 时序先后 | 实线 + 箭头 | before, after, 随后 |
| `assoc` | 结合、互作，无方向 | 虚线，无箭头 | binds, interacts, 结合 |
| `contain` | 包含、隶属 | 虚线包围框或分区 | contains, part of, 属于 |

箭头方向恒为"上游 → 下游"；`inhibit` 的平头杠画在**被抑制方**一侧。层级关系（包含/并列）不要画成并列节点：同一上游的两个下游自动落在同一层并排，包含关系用 `groups` 或 `regions` 的包围框表达。完整动词表见 `references/relation-grammar.md`。

## 5. 检查项与修法

`check_report.json` 里每个检查项带 `status`（pass/warn/fail）与 `detail`。

| 检查项 | 失败含义 | 修法 |
|---|---|---|
| `edge_node_clearance` | 关系线穿过节点框 | 减少层数、把该关系改为经中间节点，或调整 `gap_y` |
| `node_overlap` | 节点重叠 | 缩短标签（`max_label_width`）、减少同层节点 |
| `label_fit` | 文字溢出节点框 | 缩短 `label`，或改用 `sublabel` 放补充信息 |
| `text_inside_page` | 文字出画布 | 减小字号、缩短注释、改用 `--width-mm` 加宽 |
| `edge_crossings` | 交叉过多 | 调整节点声明顺序（影响层内排序） |
| `label_grounding` | 标签在材料中找不到原文 | 核对是否自造名称；确认是合理改写就在 `uncertainty` 里写明 |
| `number_grounding` | 数值未在材料中出现 | 删除或改回原文数值 |
| `source_locators` | 有元素缺来源 | 补 `source` |
| `legend_matches_data` | 图例与数据类别不等 | 检查 `series_field` 是否取错列 |
| `min_font_size` / `min_line_width` | 字号/线宽低于期刊下限 | 换 preset 或调 `label_size`/`edge_sw` |
| `png_resolution` | 位图分辨率不足 | `--dpi 600`（线图 600，含半调图 300 起） |
| `pdf_fonts_embedded` | PDF 未嵌字体 | 换字体栈或检查 matplotlib 版本 |

`fails` 非空时 `result.json.status` 为 `partial`。**这是诚实标记，不要改报告去凑 `ok`**：把未达标项写进 `uncertainty` 说明影响即可。

## 6. 异常处理

| 症状 | 处置 |
|---|---|
| `case.json` 缺字段或不是合法 JSON | `read_case` 会返回空 dict；改为直接扫描 `/input` 下的材料，`case_id` 用目录名 |
| 没有可读文本（纯扫描 PDF） | `draft` 报告 `corpus_chars: 0` → 先用 `ocr-tool` 转文本再重跑；OCR 也不可得则照常出图，但 `uncertainty` 写 `grounding_skipped`、`status` 保持 `partial`，绝不把"没核对"写成"已核对" |
| PDF 无文本层 | `load_corpus` 依次尝试 pdftotext → pypdf → PyMuPDF；都失败则同上 |
| 材料自相矛盾（同一关系既激活又抑制） | 不要二选一蒙过去：按出现位置分别建边并加 `label` 区分条件，在 `uncertainty` 写明冲突行号 |
| 字体缺失 | `resolve_font` 报告实际解析到的字族；SVG 仍按 Arial→Helvetica→DejaVu 声明，PDF 嵌入实际字体 |
| 渲染异常 | 程序捕获后仍写 `result.json`（`status: failed` + 错误类型），不会静默产出空图 |
| 图过大/过小 | `--preset nature|elsevier|acs|thesis` 或 `--width-mm`；双栏 180 mm、单栏 89 mm |

## 7. 交付物

每次运行输出到 `/app/output`：

- `figure.svg` — 分层源文件（`layer-regions / nodes / edges / arrows / labels / legend`），文字为 `<text>`，可直接在 Illustrator/Inkscape 改；
- `figure.png` / `figure.pdf` / `figure.tiff` — 导出件，含尺寸、DPI、SHA-256 记录；
- `preview.png` — 供人眼检查遮挡、误连、文字溢出；
- `spec.normalized.json` — 图的可复用源（改它即可重绘）；
- `check_report.json` — 全部检查项；
- `result.json` — `case_id`、`status`、`outputs`、`elements`、`relations`、`legend`、`data_mapping`、`checks`、`sources`、`uncertainty`、`change_record`，并对 `case.json` 的 `output_contract` 逐字段回填（无法产出的字段明确写 `not_produced`）。

## 8. 自查与复现

```bash
python /skills/weekly-skill/scripts/figforge.py selftest          # 机制图 / 数据图 / 编辑 三条链路
python /skills/weekly-skill/scripts/figforge.py check --out /app/output
```

同一 spec 重复运行，SVG 字节一致（布局确定性，无随机数）；差异只应来自你改动的字段。

## 9. 边界

本 Skill 不做：统计检验与显著性判定、数值计算、版式设计、图像美化、文献综述。图中每个实体、关系、数值的证据责任在使用者：工具负责"发现并报告不一致"，不负责替作者裁定科学结论。
