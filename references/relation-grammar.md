# 关系语法与方向判定

图错得最多的不是画工，而是关系。三类错误在此集中出现：极性画反（抑制画成激活）、方向颠倒（上下游对调）、结构错位（包含画成并列）。本表把"原文说法 → 图元"固定下来。

## 1. 动词到语义

| 语义 | kind | 英文动词（词干匹配） | 中文动词 |
|---|---|---|---|
| 激活 | `activate` | activate, promote, induce, enhance, upregulate, increase, stimulate, drive | 激活、促进、上调、增强、诱导、提高、增加、驱动 |
| 抑制 | `inhibit` | inhibit, suppress, repress, downregulate, block, prevent, reduce, decrease | 抑制、下调、阻断、降低、减少、阻遏 |
| 催化 | `catalyze` | catalyze, phosphorylate, cleave | 催化、磷酸化、切割 |
| 流程推进 | `flow` | lead to, produce, yield, convert, then, next, proceed | 导致、产生、转化为、生成、流向、随后、下一步 |
| 时序 | `temporal` | before, after, follow, precede | 先于、后于、之前、之后 |
| 结合/互作 | `assoc` | bind, interact, associate, complex, colocalize | 结合、相互作用、互作、复合 |
| 包含 | `contain` | contain, include, part-of, belong, within | 包含、属于、位于、组成 |

匹配顺序：先精确 `kind`，再动词表精确匹配，再按最长词干做子串匹配。未命中时默认 `activate`——**这是保守默认，不等于正确**，务必人工核对或显式写 `kind`。

## 2. 标记语义

| kind | 线型 | 终点标记 | 读法 |
|---|---|---|---|
| `activate` | 实线 | 实心三角 | "上游促使下游" |
| `inhibit` | 实线 | 平头短杠（画在被抑制方） | "上游压制下游" |
| `catalyze` | 实线 | 空心圆 + 三角 | "上游催化下游的转化" |
| `flow` / `temporal` | 实线 | 实心三角 | "随后发生/流向" |
| `assoc` | 虚线 | 无 | "二者结合，无方向" |
| `activate_indirect` / `inhibit_indirect` | 虚线 | 三角 / 平杠 | 证据为间接（如抑制剂处理后的表型） |
| `contain` | 虚线框 | 无 | "属于同一结构/房室" |

极性判定看**作用方**而不是看结果词。例："SPRY2 inhibits RAF by negative feedback" 中作用方是 SPRY2、被作用方是 RAF，箭头从 SPRY2 指向 RAF，平杠落在 RAF 一侧；不要因为"反馈"就画成 RAF→SPRY2。

药物与处理同理："gefitinib reduces ERK phosphorylation" 画成 `gefitinib --⊣ ERK`，`label` 写 `42% of control`，不写成 ERK 抑制药物。

## 3. 方向与层级

- 箭头恒为上游 → 下游。若原文用被动语态（"RAF is activated by RAS"），作用方仍是 RAS。
- 同一上游的多个下游落在同一层横向并列；不要因为书写顺序把它们串成一条链。
- 反馈边（下游指回上游）不改变主链分层，走右侧通道绕行，避免穿过中间节点。
- 纯源节点（无入边、单出边）会被放到其靶点上一行：抑制剂因此紧邻被抑制对象，而不是飘在图顶。

## 4. 包含与并列

- 房室/结构归属用 `regions`：膜、胞质、细胞核、细胞外，自上而下成带。
- 复合物成员用 `groups`：虚线框圈住成员，成员之间再用 `assoc` 连接。
- 严禁把"属于"画成"并列"：并列意味着同层同级，包含意味着空间嵌套。这一条是审稿人最常挑的结构错误。

## 5. 证据强度与线型

原文措辞决定线型，不要一律实线：

| 原文措辞 | 建议 |
|---|---|
| "activates / directly binds" | 实线 |
| "is required for / is associated with" | 虚线 + `activate_indirect` |
| "may / might / is proposed to" | 虚线，并在 `uncertainty` 注明为推测 |
| "in vitro / in cellulo" 限定 | 在 `label` 或 `sublabel` 写条件，不省略 |

## 6. 歧义处置

材料同一关系出现两种极性（不同条件、不同组织）时：

1. 建两条边，各自带 `label` 写明条件；
2. `source` 分别指向两处行号；
3. 在 `result.json.uncertainty` 写入 `relation_conflict`，列出两处位置。

不要合并成一条"双向箭头"——那既丢失条件，也误导读者。
