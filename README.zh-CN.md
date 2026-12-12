# Mathematician Humanizer v3

[English](README.md) · 简体中文

从可手算的例子和读者背景出发，学习数学理论、重建论文论证、独立推导与验证，再组织清楚的讲解。知识衔接、检索、算例、证明和表达围绕同一数学目标推进。支持中文和英文，也可用于已有数学文本的改写。当前源码版本为 **3.0.0**，实际部署版本与来源提交见[服务状态](https://mathematician-humanizer.proffitteoy.chatgpt.site/health)。

表达规则改编自 [Humanizer 3.1.0](https://github.com/blader/humanizer/tree/225a6f39ac85f76ee48dbad772ea4abe4ed6c9d8)，保留全部 26 项主题及 [Siqi Chen（2025）的 MIT 通知](references/upstream-LICENSE.txt)；本项目增补数学理解协议和论证习惯。

[在线使用](https://mathematician-humanizer.proffitteoy.chatgpt.site/) · [下载技能包](https://github.com/proffitteoy/Mathematician-Humanizer/releases/download/v3.0.0/mathematician-humanizer-3.0.0.zip) · [快速开始](#快速开始) · [示例](#讲解示例) · [文档](#文档) · [变更记录](CHANGELOG.md)

## 快速开始

在 ChatGPT 或 Codex 中启用 **Mathematician Humanizer** 插件，附上论文原文或已核对的提取文本，并说明读者背景：

```text
从一个可手算的最小非平凡例子出发，带我理解这篇论文的核心构造。
结合当前对话和相关笔记判断需要补的背景，不预设我掌握了全部概念。
随着例子推广引入定义，独立推导关键步骤，检查假设、边界和反例。
遇到资料缺口再实际检索并阅读原始资料；推不出时明确卡点。
先讲清当前关键点，再根据反馈继续，最终让我能独立重建核心推导。
```

想弄清一个构造是怎么想到的，可以说“回到还没引入这个辅助量的地方，讲讲当时有哪些线索”。想自己做时，可以说“换一道题让我试试，先别告诉我用什么方法”。交来尝试以后，助手沿用你的推导，按需给提示。普通讲解不会主动插入测验。

`prepare_explanation_task` 支持无论文启动。`discover` 讲方法选择与迁移，`practice` 用于试做，`attempt` 携带原题、作答和给过的提示。默认 auto 按 `needs` 的依赖顺序选动作，无 needs 时回应已有作答或先规划。知识记录带依据和日期，局部讲解保留未决问题，最终成稿仍需审核。见[调用示例](docs/architecture.md#统一数学任务与动作路由)。

润色句子或段落时可直接说“只润色，保留公式与引用，不新增事实”。`prepare_mathematical_rewrite` 默认选择 `polish`，不要求检索或证明图；`audit_rewrite` 检查实际候选稿。检索与增加引用分别设置，完整规则通过 `get_writing_guide` 按需读取。

修订支持候选哈希绑定的精确局部补丁，保留未改文字，并重新审核修改后的稿件。反馈分别报告表达测量和数学材料覆盖情况；八项统计、重复正文行及覆盖计数都不能替代内容判断。补丁参数与宿主用法见[运行协议](docs/architecture.md#短文任务与最终候选)。

已有插件继续使用原连接。首次连接由 Sites 完成 OAuth 身份验证；使用 `get_writing_guide` 可查看完整规则。当前聊天若仍显示旧的三个入口，重新打开聊天或扫描工具。站点的实际版本与来源提交见[服务状态](https://mathematician-humanizer.proffitteoy.chatgpt.site/health)。

也可让支持本地 skill 的助手读取 [SKILL.md](SKILL.md)，安装后通过 `$mathematician-humanizer` 调用。完整安装步骤见[本地 skill 安装](docs/architecture.md#本地-skill-安装)。

## 讲解示例

讲最小二乘的唯一性，我想找个例子，让两组不同的系数给出同一个最优拟合向量。

> 给矩阵添一列，就多了一个可以调的系数。只要这一列还在原来的像空间里，离目标最近的点就不会动。那就把现成的一列再抄一遍。假如原来的系数是 3，现在给这两列配上 1 和 2 可以，配上 5 和 −2 也行。只要加起来是 3，写出来的都是同一个最近点。

讲解正文直接陈述条件、用途和推导。短符号与等式优先行内排版，最终文章默认全文最多 **3 个独立公式块**；局部学习与手算按当前需要分配公式，必要推导与受保护原文形成的例外应明确记录。工具提供真实计数和位置，供模型结合内容复核。

段落围绕完整论证展开，让条件、关键推导和结果连起来。用户要求调研时先实际查资料，记录独立作品与读取范围；同一文章的镜像和版本合并处理。检索由调用助手使用可用工具执行，MCP 本身只准备任务和检查工作材料。

- [同题改写](examples/rewrite.md)包含原稿、终稿与内容保护回执。调用 `get_reference(name="example")` 可一次读到改写说明和两份全文。
- [论证结构示例](examples/argument.md)：原文锚点、依赖图、阶段任务及审核门槛。

[读者试读方案](docs/prompt-engineering.md#数学理解试读)把阅读、合上讲解后的复述和新题尝试分开。已有示例和工具可供演练，真实论文的独立数学审阅与读者评价仍待完成。

当前能力专注于数学理论学习、论文理解、推导与研究。计算机科学、数据科学等相邻领域的材料如果以定理或推导为主，也可以按同一数学目标准备任务；目前没有针对其他学科的专门工具。

## 运行方式

| 方式 | 适用任务 | 环境与数据处理 |
|---|---|---|
| 在线插件 | 论文阅读、阶段讲解、证据检查与表层测量 | Sites OAuth；每次调用携带原文，应用不保存论文 |
| 独立 skill | 使用助手阅读材料和改写文本 | 无需 Python；自动测量需另接工具 |
| 本地 Python / MCP | 本地解析、证据图、统计与审核 | Python 3.11+；PDF/MCP 为可选依赖，材料留在本地进程 |

### 本地工具

```sh
git clone https://github.com/proffitteoy/Mathematician-Humanizer.git
cd Mathematician-Humanizer
python -m pip install -e ".[mcp,pdf]"
style-compiler read-paper examples/argument.tex -o paper.json
style-compiler reconstruct paper.json examples/argument.annotations.json
```

最后一条命令返回主定理的前置节点顺序和实际检查结果。回执文件拒绝覆盖，重复运行时选择新路径。完整工作流与预期输出见[可重放例子](examples/argument.md)。

本地 MCP 默认使用 stdio：

```sh
mathematician-humanizer-mcp --resources .
```

### 公网 MCP

```text
https://mathematician-humanizer.proffitteoy.chatgpt.site/mcp
```

服务使用 Streamable HTTP，Sites 负责 OAuth 验证，无需另配模型 API 密钥。网页公开访问与 MCP 的连接认证分别处理；匿名 MCP 请求会返回 OAuth 发现信息。

工具覆盖原文解析与重读、证明依赖检查、数学任务路由、数学审查回执、表层测量及改写入口，以及无需论文图的候选审核。精确参数、十个工具的区别和本地接口见[运行协议](docs/architecture.md#工具与输入)。

公网论文输入使用 `paper={"text":"原文","format":"latex","source":"来源标识"}`，也可提供有序 `chunks` 数组。单篇上限 2,000,000 个 Unicode 码点，请求另受 8 MiB 限制。PDF 应先本地提取并核对公式；客户端和托管平台按各自策略处理请求。

## 验证范围

解析器保留原文和位置；模型标注数学依赖，程序核对引文、环路、阅读覆盖与审核回执。数学解释和终稿由调用模型完成，证明正确性仍需内容审阅。

统计反馈报告当前稿的实际观察量。独立公式数量与句型提示属于表达检查，不用来推断作者身份或给文章打分。固定语言学解析器仅在本地使用；三篇真实论文的盲评与消融方案见[评价计划](docs/prompt-engineering.md#工程与行为评价)。

## 文档

| 文档 | 内容 |
|---|---|
| [SKILL.md](SKILL.md) | 助手的完整工作流、表达规则与示例 |
| [数学理解协议](references/mathematical-understanding.md) | MAR、原文锚点与阶段交接 |
| [安装与运行协议](docs/architecture.md) | 安装、工具参数、输入限制与维护命令 |
| [Prompt 工程](docs/prompt-engineering.md) | 阶段合同、动机重建与评价方法 |
| [数学理解的研究依据](docs/proof-understanding-research.md) | 独立原始资料、方法比较、限制及 Cauchy 定理案例 |
| [研究与来源](docs/research.md) | 冻结统计、规则依据及证据范围 |
| [验收条件](docs/ACCEPTANCE.zh.md) | 数学内容、表达与工程检查标准 |

## 开发与反馈

报告问题时请附最小原文、读者背景、实际输出和需要修正的位置。涉及数学错误时，附上条件、证明步骤或原文证据。

```sh
python -m unittest discover -s tests -v
```

维护者还需核对生成卡、文档链接和示例回执；托管构建与跨运行时对照命令见[运行协议](docs/architecture.md#维护与发布)。

## 来源与许可

Humanizer 的 26 项主题、编号与分组及部分通用工作流来自固定上游版本。数学理解协议、测量实现和示例由本项目增补，参考数学博客统一以 **one of the mathematicians** 代指。

**本项目的原创内容采用 [MIT 许可](LICENSE)。** 来自 Humanizer 的内容（包括本项目沿用和改编的部分）仍按[上游 MIT 许可及版权声明](references/upstream-LICENSE.txt)分发。其他第三方内容适用各自标明的条款。
