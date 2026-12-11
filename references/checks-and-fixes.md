# 检查项、判定与修复

`check_report.json` 的结构：

```json
{
  "summary": {"counts": {"pass": 21, "warn": 0, "fail": 0, "skip": 0},
              "fails": [], "warns": []},
  "checks": [{"id": "...", "status": "pass|warn|fail|skip",
              "severity": "fail|warn", "detail": "...", "items": []}],
  "font": {...}, "colour_space": {...}
}
```

`severity` 是该项的严重级别，`status` 是本次结果。`fails` 非空时 `result.json.status = "partial"`——这是诚实标记，不要为了 `ok` 而删检查项。

## 图面几何

| id | 判定 | 含义 | 修复 |
|---|---|---|---|
| `text_inside_page` | fail | 文字超出画布 | 缩短注释/图注，减小字号，`--width-mm` 加宽 |
| `min_font_size` | fail 低于 5 pt | 最小字号 | 提高 `label_size`，或把长标签拆成 `label` + `sublabel` |
| `min_line_width` | warn 低于 0.25 pt | 最细线宽 | 提高 `edge_sw`；网格线可保留 0.4 pt |
| `node_overlap` | fail | 节点框重叠 | 减少同层节点、缩短标签、调 `gap_x` |
| `edge_node_clearance` | fail | 连线穿过非端点节点 | 见下节"穿框三步法" |
| `label_fit` | fail | 节点文字溢出自身框 | 缩短 label；必要时 `max_label_width` 调大 |
| `edge_crossings` | warn | 连线交叉数 | 调整节点/边的声明顺序（影响层内排序），或把两条长边改为经共同中间节点 |

### 穿框三步法

1. 若该关系跳过了 ≥2 层，工具本应自动改走侧通道；仍报错说明目标与源在同一侧且通道被占用 → 调整 `gap_y`（默认 30 pt）给通道腾出空间。
2. 若多个关系进入同一节点，锚点会自动分散；仍重叠说明节点太窄 → 加宽该节点（提高 `min_node_w` 或加长 label）。
3. 仍不合意时，插入一个显式的中间实体（如 `complex` 节点）承接关系，把长边拆成两段短边——这通常也更符合原文。

## 语义与溯源

| id | 判定 | 含义 | 修复 |
|---|---|---|---|
| `label_grounding` | warn（`strict_grounding` 时 fail） | 标签在材料原文中找不到 | 核对是否自造名称；若为合理改写，在 `uncertainty` 写明"改写自 X" |
| `number_grounding` | warn | 图内数值未在材料出现 | 改回原文数值，或删除该数值 |
| `source_locators` | warn | 有元素缺 `source` | 补 `文件:L行号` |
| `relation_kinds` | fail | 使用了未定义的关系类型 | 按 `relation-grammar.md` 改为合法 kind |
| `feedback_edges` | warn | 反馈边 > 2 | 检查是否把并列关系误连成环 |

## 图例与数据

| id | 判定 | 含义 | 修复 |
|---|---|---|---|
| `legend_matches_data` | fail | 图例项数 ≠ 数据系列数，或颜色非一一对应 | 检查 `series_field` 取列；确认表中无空值类别 |
| `legend_colour_unique` | warn | 多条目共用一色 | 数据图不应出现；节点图的关系图例按形状区分，可忽略 |
| `legend_unique` | fail | 图例标签重复 | 合并重复类别或修正列映射 |

## 导出

| id | 判定 | 含义 | 修复 |
|---|---|---|---|
| `svg_text_is_text` | warn | SVG `<text>` 少于文本图元 | 说明有文字被转成路径，编辑性下降；本工具不会发生，出现即为回归 |
| `svg_layers` | warn | 命名图层少于 3 | 同上 |
| `svg_units` | warn | 画布未声明 mm | 检查 `ViewBox`/`width` 是否被外部改过 |
| `png_resolution` | fail 低于 299 dpi | 位图分辨率 | `--dpi 600` |
| `pdf_fonts_embedded` | fail | 无嵌入字体流 | 确认 matplotlib ≥ 3.4 且 `pdf.fonttype=42` |
| `pdf_vector` | warn | PDF 内含位图 | 出现说明有元素被栅格化；检查是否嵌入了外部图片 |
| `pdf_pages` | fail | 无页面对象 | 导出失败，检查磁盘与权限 |
| `font_available` | warn | 请求字体不可用 | 记录实际解析字族；在有目标字体的环境重跑 |

## 报告怎么读

1. 先看 `summary.fails`：这些决定了这张图能否直接投稿。
2. 再看 `summary.warns`：多为可接受但需说明的偏离。
3. `label_grounding` 的 `detail` 直接点名未匹配的标签——逐条与原文核对，这是防止"图里出现材料中没有的基因名"的最后一道闸。
4. 把未能解决的问题写进 `result.json.uncertainty`，说明其对结论的影响，而不是隐瞒。
