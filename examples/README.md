# 最小调用示例（示意，非案例结果）

本目录是一组**合成示例**：材料、实体、关系、数值都是为演示接口而编的，不代表任何真实研究结论，也不是平台固定案例的运行结果。

## 输入

`example-spec.json`：6 个实体、5 条关系、2 个分区。内容是一个"配体—受体—激酶级联—表型"的抽象示意，附一个虚构抑制剂。

```json
{
  "nodes": [{"id": "ligand", "label": "Ligand", "kind": "molecule", "source": "example"}],
  "edges": [{"src": "ligand", "dst": "receptor", "kind": "assoc", "source": "example"}]
}
```

## 调用

```bash
python scripts/figforge.py build \
  --spec examples/example-spec.json \
  --out examples/output \
  --formats svg,png,pdf --dpi 300 --preset nature
```

（`figforge.py demo` 会用同一份 spec 直接出图，便于快速验证安装。）

## 输出

| 文件 | 说明 |
|---|---|
| `output/figure.svg` | 分层矢量源：`layer-regions`、`layer-nodes`、`layer-edges`、`layer-arrows`、`layer-labels`、`layer-legend`；文字为 `<text>`，改标签不必重画 |
| `output/spec.normalized.json` | 实际参与渲染的 spec（含默认值展开） |
| `output/check_report.json` | 本次 22 项检查全 pass |
| `output/result.json` | 结构化结果：元素、关系、图例、检查、来源、变更记录 |

运行 `build` 时另会生成 `figure.png`、`figure.pdf`、`figure.tiff` 与 `preview.png`（供人眼检查遮挡与误连），但按题目运行契约，Skill 资源目录只保留 UTF-8 文本，因此位图与 PDF 不入库——它们属于运行产物，由每次 `build` 现场生成。

## 这张示例演示了什么

1. **方向语义**：`Ligand — Receptor` 是虚线无箭头（结合）；`Receptor → Kinase A` 是实心三角（激活）；`Inhibitor X ⊣ Kinase A` 是平头杠（抑制）。
2. **分区层级**：`Extracellular` 与 `Intracellular` 是自上而下的带，跨区关系下穿，不左右混排。
3. **图例自解释**：底部自动生成"三角=激活、平杠=抑制、虚线=结合"的关系图例，颜色不承担语义。
4. **可编辑性**：SVG 里每个节点是 `<g id="node-...">` 下的 `<rect>` + `<text>`，改字只需改 `<text>` 内容；改结构则改 spec 重跑。
5. **检查闭环**：穿框、重叠、溢出、字号、线宽、DPI、字体嵌入逐项报告。

## 自己改一次

```bash
echo '{"ops":[{"op":"relabel","id":"kinase_a","label":"Kinase A (S473)"},
              {"op":"retype","src":"kinase_b","dst":"phenotype","kind":"inhibit"}]}' > /tmp/ops.json
python scripts/figforge.py edit --spec examples/example-spec.json --ops /tmp/ops.json --out /tmp/edited
```

`/tmp/edited/edit_log.json` 会记录两处改动的前后值，`preview.png` 可直接对比。
