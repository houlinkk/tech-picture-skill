# spec 字段参考

一份 spec 就是一个 JSON 对象。`figforge build --spec` 读它；`figforge edit` 在其副本上改。所有长度单位为 mm（画布）或 pt（字号、线宽、间距），内部统一换算为 pt。

## 顶层

| 字段 | 类型 | 说明 |
|---|---|---|
| `case_id` | string | 与 `case.json` 的 `case_id` 一致；缺省取目录名 |
| `title` | string | 图题，编辑性文字，不参与实体接地检查 |
| `figure.type` | `"mechanism"` \| `"chart"` | 缺省 `mechanism` |
| `nodes` | array | 实体列表，见下 |
| `edges` / `relations` | array | 关系列表，二选一，`edges` 优先 |
| `groups` | array | 包含关系的虚线包围框（可嵌套一层） |
| `regions` | array | 分区/房室，自上而下排列为水平带 |
| `legend` | array | 手工图例项（节点图）；数据图的图例自动生成 |
| `relation_legend` | bool | 节点图是否画关系符号图例，缺省 `true`（≥2 种关系时出现） |
| `strict_grounding` | bool | `true` 时"标签不在原文"升级为 `fail` |
| `source_paths` | array | 额外材料路径，相对 case 目录 |
| `note` | string | 图注脚注，参与数值接地检查 |

## nodes

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | string | 唯一标识，供 `edges` 引用；建议英文小写下划线 |
| `label` | string | 图内显示文字，尽量与材料用词一致 |
| `kind` | string | `process`（默认）\| `molecule` \| `phenotype` \| `decision` \| `input` \| `output` \| `inhibitor` \| `pathway`；只影响形状与配色，不影响语义 |
| `sublabel` | string | 第二行小字（如剂量、亚细胞定位、物种） |
| `source` | string | `文件名:L行号`，用于溯源 |
| `quote` | string | 原文片段，供人工复核 |
| `fill` / `stroke` | color | 覆盖默认配色 |
| `x` / `y` / `w` / `h` | float（pt） | **固定坐标模式**：当所有节点都带这四项时，跳过自动布局，直接用给定几何（用于 `ingest-svg` 导入的图稿保真编辑）。只给部分节点会被忽略 |

形状规则：`process` 圆角矩形、`molecule` 椭圆、`phenotype` 胶囊形、`decision` 菱形、`inhibitor` 虚线框。

## edges

| 字段 | 类型 | 说明 |
|---|---|---|
| `src` / `dst` | string | 必须是已声明的 `id`；`src` 为上游（作用方） |
| `kind` | string | `activate` \| `inhibit` \| `catalyze` \| `flow` \| `temporal` \| `assoc` \| `contain` \| `activate_indirect` \| `inhibit_indirect` \| `modulate` |
| `verb` | string | 原文动词。与 `kind` 冲突时会被 `direction_conflict` 报出 |
| `label` | string | 边长注释（如 `42% of control`、`24 h`），白底避让 |
| `source` | string | 该关系的证据位置 |

省略 `kind` 时由 `verb` 推断（中英文动词表见 `relation-grammar.md`）。

## regions / groups

```json
"regions": [
  {"id": "membrane", "label": "Plasma membrane", "members": ["egf", "egfr"],
   "fill": "#F4F7FA", "stroke": "#C9CED6", "source": "notes.md:L3"}
]
```

- `regions` 的成员按声明顺序形成**自上而下的带**。这样膜、胞质、细胞核不会左右混排，跨区关系自动走下穿线。
- 未列入任何 `region` 的节点单独成带，不画包围框。
- `groups` 用于"包含但不分区"的情形，画成虚线框；成员仍参与层级布局。

## chart

| 字段 | 说明 |
|---|---|
| `kind` | `bar` \| `grouped_bar` \| `stacked_bar` \| `line` \| `scatter` |
| `table` | CSV/TSV/JSON 路径，相对 case 目录；也可直接给 `rows`（数组） |
| `x_field` / `series_field` / `value_field` / `error_field` | 列名映射 |
| `y_label` / `x_label` / `unit` | 轴标题与单位；`unit` 会并到 y 轴标题括号内 |
| `width_mm` / `height_mm` | 缺省 89 × 55 mm（单栏） |
| `panel` | 面板字母 |
| `note` | 图下脚注，写明误差棒含义等 |

图例项与颜色由 `series_field` 的去重取值顺序生成，颜色取自配色表，一一对应。

## 样式覆盖（CLI 参数）

`--preset nature|elsevier|acs|thesis`、`--width-mm`、`--label-size`、`--gap-x`、`--gap-y`、`--dpi`、`--formats svg,png,pdf,tiff`。

## 外部 SVG 导入（ingest-svg）

```bash
python figforge.py ingest-svg --svg input.svg --case-id <id> --out spec.json
```

导入规则：`<rect>/<ellipse>/<circle>` 成为节点（含坐标、尺寸、fill/stroke，ellipse/circle 记 `kind: molecule`）；宽幅背景面板（宽 ≥ 0.6 画布宽或面积 > 25%）成为 `regions`；底部短文本归入 `legend`；`<line>/<polyline>/<path>` 端点匹配到最近节点，生成候选边。导入的边一律 `kind: "modulate"`（方向与极性**不推断**），并带 `"uncertain": true`，必须回原文确认后改写。

## 编辑操作

```json
{"ops": [
  {"op": "relabel", "id": "erk", "label": "ERK1/2"},
  {"op": "retype", "src": "a", "dst": "b", "kind": "inhibit"},
  {"op": "add_node", "node": {"id": "x", "label": "X", "kind": "process", "source": "f:L1"}},
  {"op": "remove_node", "id": "y"},
  {"op": "add_edge", "edge": {"src": "a", "dst": "x", "kind": "activate", "source": "f:L1"}},
  {"op": "remove_edge", "src": "a", "dst": "b"},
  {"op": "set", "path": "title", "value": "新图题"},
  {"op": "set", "path": "chart.kind", "value": "line"}
]}
```

每条操作的前后值写入 `edit_log.json`；`add_edge` 引用不存在的节点时记入 `problems` 而不中断其余操作。
