# 同题改写：最小二乘的唯一性

完整[原稿](rewrite.original.txt)与[终稿](rewrite.final.txt)为本项目原创演示，由语言模型生成。文档保留实际修改和工具回执，供逐项核对。

原稿一开头就宣布要区分拟合向量和系数。上一稿删掉了赞语，却仍把这个区别在开头说一次、结尾再说一次。写到正交投影的时候，读者还不知道，既然题目求的是系数，怎么忽然去找一个点了。

这次我把算误差时用不着的东西先搁下。两组系数给出同一个向量，算一次误差就够了。这样才有理由把像空间里的点当作未知量。等到最近点选定，再回头找系数，开头省掉的那一步就成了后半篇的问题。

[检查回执](rewrite.check.json)对应本页终稿。原稿的行内公式按原顺序保留。正交分解给出换点后多出的平方误差，两个原像之差落在核里给出系数的全部自由度。文中的“我”指本例的讲解者。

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
