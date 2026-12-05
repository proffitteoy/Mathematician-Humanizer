# 同题改写：最小二乘的唯一性

完整[原稿](rewrite.original.txt)与[终稿](rewrite.final.txt)为本项目原创演示，由语言模型生成。文档保留实际修改和工具回执，供逐项核对。

原稿用“不可或缺”“理解唯一性的窗口”“至关重要”等强调替代解释。终稿直接区分两种唯一性：正交分解确定最优拟合向量，核刻画恢复系数时的自由度，满列秩排除这部分自由度。推导以连贯陈述展开，保留全部原有行内公式。

本次自查保留目标函数、正交分解、最优系数集合与满列秩条件。非负性和核方向说明来自已有等式与线性代数定义，未增加假设。终稿使用 0 个独立公式块，也没有预设读者问答；短等式都留在解释句中。

实际检查结果见 [check.json](rewrite.check.json)，其中包含公式保护、候选稿哈希和 `presentation` 反馈。原稿保留为待改材料；其中的空泛否定转折用于与终稿对照。词面检查和示例自查的证据范围限于本例。

示例目录同时保留[带证据的论证结构例子](argument.md)。历史说明及其回执可从提交 `9a98044663d664cc6d9e4dd7d93f2b79a9a812a9` 追溯，历史失败数值仍由冻结研究清单绑定。

## 使用新的短文候选接口

本地 Python 可直接准备不需要论文图的任务：

```python
from math_exposition.workflow import prepare_rewrite, audit_rewrite

original = "我们要证明的不是逐点收敛，而是一致收敛。"
task = prepare_rewrite(original)
candidate = original
receipt = audit_rewrite(original, candidate, task["task_policy"])
assert task["task_policy"]["research"] == "off"
assert receipt["next_action"] == "needs_review"
```

本例的数学对比包含具体信息，无需为了匹配提示而删掉。reviewer 应检查原文与候选，在 meaning_preservation/editorial_review 中给出精确区间和理由，并对对应 finding 作 retain 决定；审查通过后才返回 accept。即使原文未改，模式无命中也不能代替内容复核。review 字段结构和可控宿主示例见[运行协议](../docs/architecture.md#短文任务与最终候选)。上面的示例只展示实际程序行为，没有伪造数学或写作效果审核。
