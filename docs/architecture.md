# 安装与运行协议

## 安装方式

根目录 `SKILL.md` 是唯一技能正文，包含数学理解工作流、六项论证习惯与 Humanizer 26 项表达规则。`references/mathematical-understanding.md` 给出 MAR 与阶段合同；两张生成卡保留描述性研究依据。独立 skill 可不安装运行时；完整工具闭环需要 Python 和实际调用。

最小安装内容为 `SKILL.md`、`references/` 与 `agents/openai.yaml`。不需要复制 `src/`、`research/` 或安装 Python。根目录单一入口、技能元数据与具体前后例子的写法参考 Humanizer；本项目不承诺未经验证的平台插件兼容性。

### 本地 skill 安装

获取仓库后，从包含 `SKILL.md` 的根目录运行。以下命令安装到当前用户的 Codex 技能目录，保留参考文档和完整上游许可。

Windows PowerShell：

```powershell
$skillTarget = Join-Path $HOME ".agents/skills/mathematician-humanizer"
New-Item -ItemType Directory -Force $skillTarget, "$skillTarget/references", "$skillTarget/agents" | Out-Null
Copy-Item .\SKILL.md -Destination $skillTarget -Force
Copy-Item .\references\* -Destination "$skillTarget/references" -Recurse -Force
Copy-Item .\agents\* -Destination "$skillTarget/agents" -Recurse -Force
```

macOS / Linux：

```sh
skill_target="$HOME/.agents/skills/mathematician-humanizer"
mkdir -p "$skill_target"
cp SKILL.md "$skill_target/"
cp -R references agents "$skill_target/"
```

安装目录应直接包含 `SKILL.md`，重启助手后调用 `$mathematician-humanizer`。单项目安装可将目标改为项目的 `.agents/skills/mathematician-humanizer/`。更新时先 `git pull --ff-only`，再复制同一组文件；复制会覆盖同名文件，手动修改过的安装内容应先保留。

Python 工具安装使用 `python -m pip install -e .`；需要 PDF 与 MCP 时使用 `python -m pip install -e ".[pdf,mcp]"`。核心命令需要 Python 3.11+，固定仪器和托管构建另有下文的版本要求。

## 工具与输入

| 工具 | 本地输入与行为 | 公网输入与行为 |
|---|---|---|
| `get_writing_guide` | 读取资源目录的完整 skill | 读取固定提交的完整 skill |
| `get_reference` | `name` 选择 style/statistics/example/license/understanding | `document` 或 `name` 选择同组参考。两端的 `example` 均返回改写说明及完整原稿、终稿 |
| `prepare_mathematical_rewrite` | `text`、`language`、`reader` 及任务策略选项，返回本次精简规则与真实反馈 | 另兼容 `audience`；同样支持 `explain_changes`；短稿上限 30,000 码点 |
| `audit_rewrite` | `original`、`candidate`、完整 `task_policy`、可选 `review`；不需要论文图 | 相同输入与规则，回执绑定当前原文、候选、策略与规则版本 |
| `analyze_paper` | `text`、`format`、`source`，返回进程内文档 ID 与目录 | `paper` 内提供 text 或有序 chunks；默认返回目录，可用 include_text 返回完整结构 |
| `upload_paper_chunk` | 分块索引、总数与 upload_id，精确拼接 | 使用 paper.chunks；公网不保留上传状态 |
| `read_paper_source` | `document_id`、`start`、`max_chars` | 每次携带 paper，再指定窗口 |
| `query_proof_dependencies` | 文档 ID、annotations、可选 targets | paper、annotations、可选 targets |
| `prepare_explanation_task` | request 可无原文启动；文档 ID 按阶段提供；auto、needs、attempt、learner_state 或显式 stage | 同一任务合同；涉及原文时携带 paper |
| `audit_mathematical_exposition` | 源文档、标注、baseline、candidate、可选 review | 同类材料；每次携带 paper |
| `measure_exposition` | 由 analyze / audit 等接口返回测量 | 独立接收 text 与语言、体裁、读者、参考来源 |

当前源码的两种 MCP 各有十个工具：本地含上传接口，Worker 含独立测量接口。线上版本与来源提交以 `/health` 为准。原文位置为 Unicode 码点半开区间；分块不能丢失、插入或归一化字符，不能将文档 ID 当作公网持久存储。

### 统一数学任务与动作路由

同一个数学目标按当前缺口选择和重入动作。现有 `prepare_explanation_task` 的 stage 默认 auto；请求没有原文时提供 request，有原文时本地用 document_id、公网用 paper。已有显式 stage 和原文参数保持兼容。

```json
{
  "request": "从一个可手算例子理解商空间，并逐步重建关键推导",
  "learner_state": [{
    "concept": "商空间",
    "status": "encountered",
    "evidence": "本次说见过定义，尚未确认能独立运用",
    "observed_at": "2026-12-09"
  }],
  "needs": [{"kind": "background", "reason": "先算清等价类里哪些对象被识别"}]
}
```

这次返回 stage=example、当前 request、知识记录和 routing。needs 按调用方确认的数学依赖排序，auto 取第一项：background→example、source→literature、derivation→derive、verification→verify、explanation→teach、discovery→discover、practice→practice、expression→rewrite。没有 needs 时，提供实际作答 attempt 就进入 practice，否则先 plan。显式 stage 优先。工具不从关键词识别意图，不把动作准备当成缺口已经解决。完成一步后调用方根据真实产物与反馈更新 needs。

learner_state 的每项只含 concept/status/evidence/observed_at，状态为 unknown/encountered/understood/independent，日期必须是有效 YYYY-MM-DD；每项需要具体依据。它与 known_nodes、reading_coverage 和证明 coverage 分别保存，不由笔记存在、读过论文或审核通过推断掌握。全部状态随调用携带，服务不加载私有仓库、不持久化个人记忆、不自动更新博客或笔记。

plan/example/derive/verify/teach/discover/practice/rewrite 以及无原文的 literature 返回 output_scope，明确为进行中的工作。带 annotations 时局部动作仍执行真实证据检查并保留全部图 findings；teach 不要求全局 findings 清空，不发最终成稿通过回执。exposition/editorial 保持原有门槛，最终交付不能用局部任务代替审核。rewrite 返回指向 prepare_mathematical_rewrite 的 handoff，具体文本权限与候选检查继续由已有工具负责。

**构造与试做**　想了解一个做法怎样产生时，可传入 `{"stage":"discover","request":"怎样想到把乘积等于单位元的元组拿来计数？"}`。这是可无论文启动的数学重建。有原文证据的论文动机阶段 motivation 仍按原合同工作。普通讲解用 teach，不必先出题。

想自己做时，先用 `{"stage":"practice","request":"我想自己试试怎样找出所有最优系数"}` 准备题面。等读者真的作答后，仍用原目标，按实际对话填写。下例中的题面、回答与提示都是教学演示。

```json
{
  "request": "我想自己试试怎样找出所有最优系数",
  "attempt": {
    "question": "拟合向量为 (s+t,0)，目标为 (1,2)。平方误差最小时，系数有哪些？",
    "response": "我得到 s+t=1，所以只能是 (1,0)。",
    "hint": "先把误差平方写成两项。"
  }
}
```

此时 auto 返回 stage=practice、routing.basis=learner_attempt、回应作答的 instruction 和原样的 attempt。本地与 Worker 的 `tools/list` 使用同一份 `attempt` 定义。question、response 必填，hint 只在已经提供帮助时填写，三者均为 1–30,000 码点的非空文本。attempt 可省略或为 null，未作答时不传空字符串。指定阶段或首个 need 指向其他动作时，混入 attempt 会报错。准备任务不改变 learner_state，调用助手按真实作答决定是否更新概念依据、日期和后续 needs。程序不判分，服务不记忆前一轮。

CLI 使用相同入口，原文路径可省略；needs、learner_state、attempt 分别从 JSON 文件读取。下例 attempt.json 只含上面 attempt 的对象内容。长请求可用与 `--request` 互斥的 `--request-file`，按 UTF-8 读取并保留 BOM、CRLF 和空白，避开操作系统的命令行长度限制；两种入口均执行 30,000 Unicode 码点上限：

```sh
style-compiler prepare-explanation auto --request "从可算例子理解商空间"
style-compiler prepare-explanation auto --request "继续同一个数学目标" --needs needs.json --learner-state learner.json
style-compiler prepare-explanation auto --request-file request.txt --needs needs.json
style-compiler prepare-explanation discover --request "怎样想到用轮换来计数？"
style-compiler prepare-explanation practice --request "我想自己试试怎样找出所有最优系数"
style-compiler prepare-explanation auto --request "我想自己试试怎样找出所有最优系数" --attempt attempt.json
```

MCP 的 request 保持字符串或显式 null；矩阵文本、JSON 样式文本和字面字符串 `"null"` 不被再次解析。needs 和 learner_state 应直接提供 JSON 数组，不将数组编码为字符串。

### 短文任务与最终候选

`prepare_mathematical_rewrite` 保留原有参数，另接收 `task=polish|explain|proof_audit|research`、`research=off|on_gap|required`、`citation_policy=preserve_existing|add_verified`、`locks` 字符串列表和 `explain_changes=false`。省略任务时选择 polish；explain/proof_audit 默认 on_gap，research 默认 required。返回的 `task_policy` 包含来源、新主张、交付与必需审核要求；`guide` 现在是本次精简说明，完整 skill 通过 `get_writing_guide` 获取。公式与引用编号不会触发任务升级。本地和 Worker 的改写准备/审核入口拒绝未声明参数，避免静默忽略调用方要求。

检索、增加引用与保留已有引用分别处理。例如：

```json
{"text":"结论成立[1]。","task":"polish","research":"required","citation_policy":"add_verified"}
```

这会要求实际资料读取与来源复核，允许补引文，但仍禁止增加事实或数学主张。`research=required` 单独使用时仍保留原有引用策略；给定资料足够时也可 off + add_verified。模型使用外部检索工具，准备接口不执行搜索。

将准备结果的完整 `task_policy` 原样传给 `audit_rewrite`。original 和 candidate 均为正文字符串，各最多 30,000 Unicode 码点；结构化调用方先从 JSON 等外壳提取正文，本接口不提供 JSON 输出转换或容器校验。程序保留公式（含 LaTeX equation/align 等环境）、Markdown 围栏/缩进/跨行代码、块引文、中文逐字引文、完整链接目标、数字引用、LaTeX 引用命令的原有序列及锁定字符串。纯润色不增加公式或新的引文内容；解释/证明核查/研究可增加有依据的推导与引文片段，仍不能删除或改写原有受保护内容。新增引用和链接需要 add_verified 并完成 source_review，引文内的引用同样受此限制；补引权限不能单独授权新增整段引文。代码和公式里的示例字面量不直接升级为文献引用。空白或只有控制/格式字符的稿件不能验收，哈希和位置仍保留原始字符。保护规则是保守的词面边界，复杂宏、非标准引用或其他字面要求应通过 locks 补充。

审核返回 `original_sha256`、`candidate_sha256`、规范 JSON 策略的 `policy_sha256` 与 `ruleset_version`。策略同时绑定输出语言与读者；preserve 保持原语言的指令不因测量语言推断而改成翻译要求。规则或保护权限变更时须更新 RULESET_VERSION 并重新导出 Worker。`blockers` 是确定违规，`review_findings` 提供规则 ID、严重性、范围、码点位置、原样片段及原因；它们需要上下文判断，不能凭词形自动删除。代码、公式、引文与 Markdown 标题中的措辞不按普通正文检查。真实问题和实质数学对比可用 retain 加具体理由保留。

`review` 绑定上述四项身份。`checks` 覆盖 `required_checks` 除 protected_content 外的每项，包含 id、pass/fail/unresolved、start/end、quote 和 reason；source_review 的 pass 另需 `sources=[{url,read_scope,supports}]` 记录实际读取与断言支撑。`decisions` 对每个当前 finding_id 给出 retain/revise/unresolved 和理由。缺审查或未决项返回 needs_review，确定阻塞或失败返回 revise，全部检查与决定完成后返回 accept。无模式命中也必须完成含义与表达复核。

`kind=model_self_review|independent_reviewer|human` 是调用方声明；`review_provenance` 明确标记内容判断为 caller_reported、execution_verified=false。程序仅核对绑定、位置和结构，不证明模型真正检索、语义保留或审查独立性。`measure_exposition`、旧 `check` 和 `editorial_revision_allowed` 不能替代最终候选审核。

短文和论文的审核工具另接收可选 `edits`，用于在当前 candidate 上应用精确补丁：

```json
{"base_sha256":"当前候选的 SHA-256","edits":[{"start":0,"end":2,"quote":"结论","replacement":"结果","reason":"此处统一术语"}]}
```

所有位置针对应用前的同一候选，以 Unicode 码点计算，支持插入（start=end 且 quote 为空）、替换和删除。哈希、逐字 quote、升序和不重叠要求同时校验；任何失败均不应用部分修改。未改区间不归一化、不重新生成。回执增加 `patched_candidate`；审核及统计绑定补丁后的正文，旧 review 不得沿用。补丁应用不授予公式或引用修改权限，内容保护仍对照最初 original / baseline 执行。短文补丁后仍需满足 30,000 码点上限。

`audit_rewrite.statistics` 由 `style_compiler.editorial.statistical_feedback` 对当前候选实际计算，`revision_targets` 汇总已判定需修改的表达、内容和有确定位置的保护问题。统计异常或最短/最长句位置不自动成为修改指令；缺失保护片段提供原文跨度，不猜测应插回的候选位置。

短文准备和审核的 statistics 标记 `detail=summary`：保留八项实际特征、计数、仪器身份与当前文本哈希，移除原始句段表和重复的规则命中。重复正文行保留总数和最多 10 项位置样例，公式位置同样最多 10 项，省略数量明确报告；版式问题保留按类型的实际计数。summary 不截断 audit 顶层的 review_findings 或必需决定，审核仍覆盖全部当前问题。需要完整位置与原文片段时，本地调用 statistical_feedback / analyze，Worker 调用 measure_exposition；独立完整测量的合同保持不变。

表达反馈的 `diagnostics` 单列正文内容字符、保护跨度和包含正文的逐字重复物理行及位置；引文、代码或标题独占的行不参与重复检查，不同公式的行不混同。`capabilities` 明确八项表层量可用，71 项本地语言学观测尚未接入该反馈入口，语义衔接和术语一致性需要内容复核。固定统计仍覆盖原始输入；新增诊断不改变其分母、参考区间或研究指纹。

论文审核的 `mathematics.coverage` 独立统计源文总量和已声明阅读量、前置节点 reviewed/assumed/gap/missing、目标论证记录及断言依据。它们来自模型/人工标注，经程序核对锚点和结构；计数完整不证明理解、依赖完整或数学正确。两类反馈各有职责，不合成总分。

### 可控宿主交付

宿主可直接调用已有 workflow 模块中的循环：

```python
from math_exposition.workflow import prepare_rewrite, run_rewrite

task = prepare_rewrite(original)
result = run_rewrite(original, task["task_policy"], generate_candidate, review_candidate,
                     max_revisions=2)
if result["status"] == "accepted":
    display(result["text"])
else:
    report_pending_review(result)
```

宿主提供两个实际模型适配函数：generate_candidate 首次接收 response_format=text 并返回正文字符串，不含 revision_instruction；修订时接收 response_format=exact_edits、base_sha256、previous_candidate、feedback、revision_instruction 和固定原文，只返回上述补丁字典，不再返回全文。review_candidate 接收 original、candidate、task_policy、audit 与 instruction，返回 review 字典。每次调用传入副本，模型不能通过改参数替换原始基线。宿主可将实际发出的这次 reviewer 请求绑定到当前哈希，并按逐字 quote 计算唯一的区间，无需让模型计算哈希或数 Unicode 字符；不得将旧调用回执重新绑定。audit 同时给出 candidate_characters，供整篇检查使用。初稿加最多两次局部补丁修订；needs_review 立即返回待核结果，不为未决审核重写文章。异常或预算耗尽也不返回可交付 text。通过后 text 与被验收候选逐字相同。已有全文修订适配函数需按新合同更新，示例见 examples/evaluate_rewrites.py。

该保证限于宿主通过此循环并只显示 accepted.text 的路径；适配函数也应避免向用户流式展示未审核稿。普通 MCP 不能强制客户端调用审核、隐藏中间文字或阻止模型自行结束。循环不自动连接任何模型、检索服务或付费 API。

### 托管 MCP

[README 的 MCP 连接入口](../README.md#hosted-mcp)提供显式选择的远程用法。当前源码为 3.0.0；Sites 站点的实际版本与来源以 `/health` 为准，本地 skill 安装仍不涉及远程调用。

托管服务保留固定 Git 来源和全部许可。实际工具列表与 source_commit 由 `/health` 返回，仓库变更不会自动部署。Sites 为 `/mcp` 做 OAuth 身份验证，现有个人插件复用原连接；匿名直连返回带资源发现地址的 401。早期 0.2.1 的 No Auth 说明已由实际连接结果取代，不改变站点公开访问范围。

MCP 适配层的构建与协议测试、ChatGPT 的工具扫描与实际调用分别验证；统计工具的测试不代表远程 MCP 已连接。更新 skill 时须另行更新和部署托管服务，并同步 README 的来源提交；不得将固定版本描述为实时同步。

### 本地 MCP

安装 `.[mcp]` 后运行 `mathematician-humanizer-mcp --resources .`，默认 stdio；`--transport streamable-http` 仅监听 `127.0.0.1:8765/mcp`。资源根固定由启动者指定，参考工具仅允许五个命名资源，不暴露任意文件读取。PDF 提取另装 `.[pdf]`，用 CLI 在本地执行，不通过 MCP 读取任意服务端路径。

`analyze_paper` 接收原文并在进程内建立索引；`upload_paper_chunk` 支持 0 起始索引、乱序传输和一致重试，拼接不加换行。最多 16 个未完成上传、64 份文档、每份 2,000,000 码点；超限明确拒绝，不静默截断。重启清空内存，没有自动远端上传或落盘。HTTP 部署到公网仍需单独设计认证、隔离和资源限制，本实现不自动做该部署。

`read_paper_source` 返回最多 20,000 码点的原文窗口、准确起止与后续游标；`query_proof_dependencies` 实际检查注释与源文，返回闭包、拓扑序、缺口和归属问题。外部来源先用同样工具提交，注释可用 `external_document_ids` 引用本进程已登记文档；CLI 则使用 `external_sources` 内嵌文档。

`prepare_explanation_task` 载入版本化 Prompt 并执行对应门槛；`audit_mathematical_exposition` 执行图、内容保护与实际统计。原来的三个入口仍保留，兼容改写入口现在返回真实表层量，但不会由短文改写自动产生论文图。

### v3 托管 Worker 适配

`site/worker.mjs` 实现 Cloudflare Worker 的无状态版本，`site/build.py` 从当前 Git 提交导出完整 skill、阶段 Prompt、许可、冻结参考及 Unicode 15.0 测量表，不调用其他模型或下载资料。分发文档通过 `git show <commit>:<path>` 读取固定提交的 blob，避免 Windows 工作区换行转换冒充原始提交字节。构建需要 Python 3.12（Unicode 15.0.0）和 Node；运行时不需要 Python。`python site/build.py` 与 `node --test site/test.mjs` 核对解析、图、规范哈希及八项量测与 Python 合成基准的一致性，不代表任意论文的数学语义验证。

公网工具每次接收 `paper={text,format,source}` 或 `paper={chunks,format,source}`，不会用不可靠的 Worker 内存假装持久保存论文。chunks 按给定数组顺序精确拼接，不额外插入字符。单篇上限 2,000,000 码点，请求另受 8 MiB 限制；数学节点最多 50,000，测量最多 20,000 个操作段和 50,000 个操作句，超限明确拒绝，不静默截断。原文读取也是无状态的，需要再次携带 paper。

当前 Worker 源码提供十个工具：保留三个旧入口，另有 analyze_paper、read_paper_source、query_proof_dependencies、prepare_explanation_task、audit_mathematical_exposition、measure_exposition 和 audit_rewrite。本地版用 upload_paper_chunk 管理进程内上传，Worker 用有序 chunks 和单独测量工具；两种接口不能混用。PDF 和固定语言学解析器仅在本地使用，Worker 处理已核对的提取文本与八项字级量测。

论文审核中的托管保护器检查公式、代码、引文和 URL 的准确序列，并将正文变化统一标为待复核；本地 check 还提供更细的词面和 Unicode 诊断。新增 audit_rewrite 的规则、任务合同与测试输入由 Python 统一导出，Worker 对相同输入返回相同判断与码点位置。两者都不证明语义保留。发布前将导出结果写入既有 Sites 检出，使用官方 source workflow 推送、保存和部署；Windows 检出用 `/upstream/** -text` 保留上游文件原始字节，防止 Git 换行转换破坏固定来源指纹。不能把 GitHub 合并或本地构建写成线上发布成功。

## 维护与发布

以下命令供维护者更新统计卡和检查仓库使用。Python 3.11+，默认只用标准库；从仓库根目录运行：

```powershell
$env:PYTHONPATH = "src"
python -m unittest discover -s tests -v
python -m style_compiler --help
python -m style_compiler compile
python -m style_compiler analyze examples/rewrite.final.txt
python -m style_compiler check examples/rewrite.original.txt examples/rewrite.final.txt
```

也可在已有 Python 环境运行 `python -m pip install -e .`，使用 `style-compiler` 命令。写作由调用 skill 的语言模型完成；这些工具用于测量、参考卡更新和内容检查，不生成文章。研究路线、冻结结果与验证边界见[研究说明](research.md)。

表达规则变更后同时核对 `SKILL.md`、阶段 Prompt、生成卡、示例和网页。`profiles.py` 的说明变更后运行 `compile`；研究文件及其冻结指纹保留原值。`check` 的 `presentation` 返回独立公式实际数量与位置、相邻堆叠及待复核句型，默认预算为 3 块。

托管构建需要 Python 3.12（Unicode 15.0.0）和 Node：

```sh
python site/build.py
node --test site/test.mjs
```

有未提交的构建输入时，默认生成工作区预览，指南、指令、改写示例和测试夹具都取当前工作区内容。预览的 `/health` 返回 `preview=true`、`source_commit=null` 和基线 `base_commit`。没有相关改动时，分发文档取 HEAD 的 Git blob。两种构建始终从固定提交读取冻结研究数据。Python 构建和 Node 重建都会核对技能、提示词和包版本。

发布前先完成源码提交。用 `python site/build.py --require-clean --output /absolute/site/checkout` 导出到既有 Sites 检出，若构建输入还有未提交改动，命令会在写入前退出。在目标目录运行 `node build.mjs` 和 `node --test test.mjs`，再通过 Sites 官方流程推送、保存和部署。发布后核对服务的 `preview=false` 和 `source_commit`。

## 代码职责

| 文件 | 职责 |
|---|---|
| `math_reader/document.py` | 原文身份、数学环境/标题、编号引用候选、可选 PDF 页码 |
| `math_reader/graph.py` | 精确证据、DAG、必要闭包、阅读覆盖、MAR 与归属检查 |
| `math_exposition/prompts.py` | 统一总控、缺口到动作的映射、知识状态与原文阶段 Prompt，显式版本 |
| `math_exposition/workflow.py` | 任务门槛、数学审查回执及数学/统计/保护审核编排 |
| `math_exposition/mcp.py` | 本地 MCP 传输、内存原文与分块接口 |
| `segmentation.py`、`features.py` | 原始码点跨度、8 项字级/句段测量与缺失原因 |
| `contracts.py`、`surface.py` | 不变文本、来源身份和保留缺口的投影；内部研究合同 |
| `linguistic/` | 71 项 POS/依存/词汇观测；可选固定本地 Stanza 适配器 |
| `statistics.py` | 文档先在分量内合并，再对分量等权；来源内配对与探索性区间 |
| `profiles.py` | 统一核对冻结输入字节、筛选 TRAIN/DEV 支持特征，编译两张风格卡 |
| `editorial.py` | 当前稿统计反馈、显式来源比较、版式与内容保护检查，不修改文本 |
| `english.py` | 可选的固定英语量测，与参考博客英语条件参考比较 |
| `style_compiler/cli.py` | 保留四个统计命令，增加 read-paper、reconstruct、prepare-explanation、audit-exposition |

依赖方向为 `contracts/segmentation → features/surface → linguistic`；统计与风格卡生成不用解析器。无模型、语料或联网操作发生在 import 时。

理解层的依赖方向为 `document → graph → workflow → mcp/cli`。workflow 复用现有 features/editorial，统计模块不反向依赖数学理解。无需为每个 Prompt 新建模型类型、调度器或数据库。

统计反馈的实现由 `style_compiler.editorial.statistical_feedback` 所有，workflow 编排审核，本地 MCP 和站点构建直接调用统计模块。`profiles.verified_research_input` 只核验调用方提供的字节：本地命令读取工作区文件，站点构建仍读取固定提交的 Git blob。`supported_surface_features` 统一筛选冻结结果中 TRAIN 与 DEV 均支持的观察，风格卡保留原有来源范围、特征唯一性和方向检查。

CLI 的阶段选项直接取自 `PROMPTS`；Worker 的数学节点种类、别名、依赖关系和概念归属类型通过既有构建 DATA 从 Python 合同导出。跨运行时算法继续分别实现，并用 Python 生成的 goldens 对照，不再手工维护这些同义清单。作答字段由 workflow 中的 `ATTEMPT_SCHEMA` 统一声明，供本地服务与 Worker 使用。

`prepare_stage` 需要图时由 `reconstruct` 完成原文及证据校验，其余阶段直接校验原文。编辑阶段复用当前调用刚重建的图，继续重算数学审核、内容保护和当前稿统计；公开审核入口仍独立重建。内部审核函数不接收工具参数或旧回执中的图，不能以通过布尔值绕过检查。Worker 使用相同的编排边界。

## 数学理解 CLI 与回执

```sh
style-compiler read-paper examples/argument.tex -o paper.json
style-compiler reconstruct paper.json examples/argument.annotations.json
style-compiler prepare-explanation motivation paper.json --annotations examples/argument.annotations.json
style-compiler audit-exposition paper.json examples/argument.annotations.json examples/argument.exposition.txt examples/argument.exposition.txt
```

最后一项没有数学 review 回执，按约定返回 JSON 并退出 2，表示还不能润色。`reconstruct` 发现未读区间、MAR 缺失、proof gap、assumed 外部条件或归属未核实时，也返回 findings 并退出 2；引文错误和图环路作为无效输入直接拒绝。退出 0 只表示当前机械检查无阻塞，不是证明有效。

schema 为 `math-document/1`、`proof-reconstruction/1`、`mathematical-task/1`、`exposition-audit/1`。详细字段在随 skill 分发的[数学理解协议](../references/mathematical-understanding.md)。所有文件输出拒绝覆盖，原文和注释由使用者显式保存。

### 门槛与审查边界

structure/proof 可以在未完成的材料上准备任务；literature 可无 annotations 启动资料初检，有标注时接收实际图和缺口，motivation 同样可收到缺口用于修复。用户要求调研时，调用模型应先执行检索与正文读取；prepare_explanation_task 只准备任务，不包含搜索引擎。exposition/editorial 要求目标闭包有 MAR 和 coverage，全文已读覆盖无空洞，图与归属 findings 清空。coverage 是模型或审阅者的声明，工具只检查这些声明的源文绑定，不证明人或模型真正阅读理解了内容。

数学审核独立记录 hypotheses、dependencies、mechanisms、attribution、scope 五类实际检查，包含候选片段、理由和原文证据。候选 SHA、源文 ID 与 reconstruction_sha256 必须匹配；证明图/MAR 改变也使旧审核失效。只要存在 fail/unresolved、图 findings 或受保护内容改变，就不允许进入语言修订。回执可以由模型提交，不能称为独立专家审查。

`editorial_revision_allowed` 只表示数学材料已满足进入编辑阶段的条件。`presentation_review_required` 单独指出表达与版式仍待复核；不能将前一个布尔值当成正文已满足全部排版要求。默认最多 3 个独立公式块，短等式优先行内。真实问题、实质对比和受保护公式按上下文处理，工具不自动删改文本。

统计审核对当前候选实际运行八项字级量并返回句级位置。显式选择 `--reference-source baike/web` 时核验冻结结果指纹，只比较研究支持的特征；短稿未满足比较支持门时不产生区间判断。该来源不是论文讲解体裁的已验证目标。默认不选参考，不将所有体裁挤进一个数值分布。英文无固定本地仪器时返回 unavailable，沿用下文单独的英语命令。

baseline 指本轮开始时已核对的讲解草稿；整篇论文与解释稿的公式序列本来可能不同，不应直接用论文全文当保护基线。授权的公式更正需要明确核查并建立新基线。程序没有自动证明语义保留。

## analyze

```sh
style-compiler analyze input.txt -o measurement.json
style-compiler analyze input.txt --models /existing/stanza-models -o parsed.json
```

输入为 UTF-8 原文件；保留 BOM、CRLF、空白和公式，SHA-256 绑定实际字节，偏移为 Python Unicode 码点半开区间。JSON 包含表层量及可选语言学量；无解析器时明确返回 unavailable。自然测量结果可能包含原跨度和来源信息，研究时保存在本地。

8 项字级指标沿用 `character-core/1.0.0` 与 `punctuation-lines/1.0.0`：F002 段落密度、F003 单句段占比、F013 句长中位数、F014 四分位距、F015 90 分位数、F016 归一 MAD、F024 相邻句长变化、F025 相邻句长秩相关。内容字符是 Unicode L/N 类别；每个含内容的物理行算操作段，标点形成操作句。它们不是词数、语义段落或质量指标。

71 项语言学量保留固定通道、原文身份、机会数、零/缺失区别、句级行和基本依存图；共享分母和相关分量不构成 71 个独立风格维度。依存图也不是论证图。公式集中在 `linguistic/schema.py`。

## summarize

每行声明一条文档全局测量，示例（数值仅为合成协议示范）：

```json
{"schema":"style-observation/1","id":"example-1","component_id":"work-1","source":"web","condition":"HUMAN","split":"TRAIN","profile":"explicit-instrument-identity","units":{"F013":"content_chars"},"features":{"F013":28}}
```

`id` 唯一。`component_id` 表示调用方已审查的版本、复制或衍生分量；代码检查已声明分量是否跨划分，不能自动发现漏标的近重复。所有记录必须有相同仪器 profile、特征集与单位。缺失写 `null`，不补零；每项报告缺失文档和不可用分量。

在每个 TRAIN/DEV、来源、条件、分量中先平均有效文档值，再等权汇总分量；这是文档描述子汇总，不是把不同机会的计数直接混成词元概率。只在同来源、同划分、同分量内计算 HUMAN − CHATGPT 的配对差值。标签由调用方提供，不认证作者身份。

默认 400 次固定种子的分量重抽样，返回探索性区间；不能解释成多重比较校正、因果效应或改写成功率。重复调用相同输入得到相同输出。TEST 导出拒绝进入此命令。

## compile

```sh
style-compiler compile
```

读取 `research/manifest.json` 绑定的最终结果与两份测量合同，核对实际文件 SHA。`research/results.json` 提供中文表层、词汇、博客体裁和留出结果；该文件保留当前规则使用的字段，历史完整导出通过清单追溯。生成：

- `references/statistical-style.md`
- `references/mathematician-style.md`

构建回执默认输出到 stdout，不在源码目录新增文件。需要保存时使用 `style-compiler compile -o artifacts/style-cards-build.json`；指定的回执文件必须尚不存在。

从仓库根目录运行。`--research` 指定冻结证据目录，`--skill` 指定单个 skill 的输出目录，默认分别为 `research` 和当前目录。编译不生成或覆盖 `SKILL.md`；正文与例子人工维护。

这一步可以重建受管理的风格卡；普通 measurement/check 输出拒绝覆盖已有文件。统计到编辑建议的映射在 `profiles.py`，明确标为解释性建议，没有用观察差值声称干预效果。新研究导出先独立检查再登记，不能靠更新指纹把旧数据改名成新证据。

## check

```sh
style-compiler check original.txt final.txt --locks locks.json -o review.json
```

`locks.json` 是必须保持出现次数的字符串列表。工具比较代码、公式、块引文、URL 与锁定字符串；数量、否定/限定、数学符号和部分模板表达变化产生复核提示。它不自动改稿；相同词频也不证明施受关系或语义相同。受保护内容改变时退出 2；其他情况的退出 0 只表示检查完成，不能代替内容审查。

## 可选解析

中文：Stanza 1.10.1，zh-hans GSDSimp nocharlm，固定模型提交 `82f2856d1cf4f933738a8a84b5ad959d156040a0`。`LocalStanza` 核对已有模型及资源哈希，逐源句解析，禁用下载。权重来源和各自许可记录在 `research/chinese-parser.json`；71 通道聚合还有明确的 Unicode 15.0.0 和跨度要求，不匹配时拒绝。

英语使用已有、与 `research/english-contract.json` 完全匹配的环境和权重：

```sh
style-compiler-english input.txt --models /existing/en-models --contract research/english-contract.json --profile research/results.json --genre math_exposition --out english.json
```

当前结果包含四类体裁的参考，按体裁的 q10/q90 检查边际差异。历史长度、时期和主题分层已退出当前目录；传入历史 profile 时仍可使用其已有长度分层。公式投影和短块排除会影响分母；英语数值不移植到中文。合同的 `contract_sha256` 保留匿名化前的历史仪器身份，当前合同字节由清单绑定；迁移后的源码有新的字节身份，不能冒充原实验重跑。

旧版本的 extract/split/fit/plan/apply 已退出当前接口。旧数据和代码可从重建前 Git 提交追溯，不在当前目录保留另一套运行路径。
