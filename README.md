# Mathematician Humanizer v3

English · [简体中文](README.zh-CN.md)

Learn mathematics from small computable examples, connect it to the reader's background, reconstruct proofs, and check derivations and counterexamples. Reading, research, reasoning and writing serve the same mathematical goal. Existing English and Chinese text revision remains available. The source version is **3.0.0**. See the [service status](https://mathematician-humanizer.proffitteoy.chatgpt.site/health) for the deployed version and source commit.

The writing rules adapt [Humanizer 3.1.0](https://github.com/blader/humanizer/tree/225a6f39ac85f76ee48dbad772ea4abe4ed6c9d8) and retain its 26 editorial topics and [Siqi Chen’s 2025 MIT notice](references/upstream-LICENSE.txt).

[Use online](https://mathematician-humanizer.proffitteoy.chatgpt.site/) · [Download the skill](https://github.com/proffitteoy/Mathematician-Humanizer/releases/download/v3.0.0/mathematician-humanizer-3.0.0.zip) · [Quick start](#quick-start) · [Examples](#examples) · [Documentation](#documentation) · [Changelog](CHANGELOG.md)

## Quick start

Enable **Mathematician Humanizer** in ChatGPT or Codex. Attach the paper or a checked text extraction, and tell the assistant what the reader already knows. For example:

```text
Start with a small example I can calculate by hand, and develop it toward this paper's core construction.
Use relevant notes and this conversation to identify the background I need.
Introduce definitions as the example grows. Reconstruct key steps and check assumptions and counterexamples.
Read primary sources when evidence is missing, and state precisely where a derivation remains unresolved.
Explain one coherent point at a time so I can eventually reconstruct the main argument independently.
```

To explore the choice of a construction, ask “What clues did we have before introducing that auxiliary quantity?” To try a new problem, ask for a variation without a hint. Share your attempt to pick up from your own reasoning. Ordinary explanations do not require a quiz.

`prepare_explanation_task` accepts a mathematical `request` without a paper. Use `discover` to explore how a method arises and where it transfers. Use `practice` for voluntary exercises. An `attempt` carries the question, the reader’s response and any hint already given. The default `auto` stage follows ordered `needs`. With none, it responds to an attempt or starts planning. Dated learner records require evidence. Local work preserves open issues and final paper exposition retains its source and audit gates. See the [task examples](docs/architecture.md#统一数学任务与动作路由) and the [offline reading trial](docs/prompt-engineering.md#数学理解试读).

If the plugin is already connected, keep using that connection. New connections authenticate through Sites OAuth. Use `get_writing_guide` for the full guide. If your chat still lists only the three legacy tools, reopen it or rescan the tools. The [service status](https://mathematician-humanizer.proffitteoy.chatgpt.site/health) shows the deployed version and source commit.

For a sentence or paragraph, ask to polish it while preserving meaning, formulas, and citations. `prepare_mathematical_rewrite` defaults to `polish`, with no search or proof graph; `audit_rewrite` checks the actual candidate. Research and added citations are separate choices.

Revisions support exact local edits bound to the candidate hash, followed by a fresh audit. Feedback separates expression measurements from declared mathematical coverage. Counts and repeated prose lines support review; they do not certify meaning or writing quality. See the [runtime protocol](docs/architecture.md#短文任务与最终候选) for patch and host contracts.

For an assistant that supports local skills, install [SKILL.md](SKILL.md) and invoke `$mathematician-humanizer`. See the [local installation instructions](docs/architecture.md#本地-skill-安装).

## Examples

To see what can be unique in least squares, I'd like to give the coefficients some room to move while keeping the set of possible fits fixed.

> Adding a column gives me another coefficient to play with. As long as the new column lies in the old column space, the closest point to the target stays put. So I'll just copy a column. If its coefficient was 3, I can give the two copies 1 and 2, or 5 and −2. Every split of 3 gives me another way to write the same best fit.

Build each paragraph around a complete step of the argument: the condition it uses, the deduction, and the result. Keep short equations inline. Final articles default to at most **three display-math blocks**; local learning and calculations use the detail the current step needs. Record exceptions for necessary derivations or protected source text. The tools report actual counts and locations for review.

When a task calls for research, the assistant searches for and reads relevant sources, records the distinct works it consulted and what it could read, and counts mirrors or versions of the same work only once. The MCP service prepares the tasks and checks the supporting material; the assistant does the searching and reading with its available tools.

- [Before-and-after rewrite](examples/rewrite.md) includes the original, the revision and the content check. `get_reference(name="example")` returns both drafts with the editing notes.
- [Proof walkthrough](examples/argument.md): passages from the source, a dependency graph, staged tasks, and review checks.

These are small, inspectable examples. Independent mathematical review and reader evaluation on real papers are still pending. The tools focus on mathematical learning, paper understanding, derivation and research. They can also help with theorem- or derivation-heavy material in adjacent fields, but do not provide dedicated tools for other disciplines.

## Ways to run it

| Mode | Use it for | Environment and data handling |
|---|---|---|
| Hosted plugin | Reading papers, staged explanations, evidence checks, and writing measurements | Sites OAuth; each call includes the source text, which the application does not store |
| Standalone skill | Reading source material and revising text with an assistant | No Python required; automated measurements require a separate tool |
| Local Python / MCP | Parsing, evidence graphs, measurements, and review | Python 3.11+; PDF and MCP support are optional; material stays in the local process |

### Local CLI and MCP

```sh
git clone https://github.com/proffitteoy/Mathematician-Humanizer.git
cd Mathematician-Humanizer
python -m pip install -e ".[mcp,pdf]"
style-compiler read-paper examples/argument.tex -o paper.json
style-compiler reconstruct paper.json examples/argument.annotations.json
```

The last command returns the order of the main theorem’s prerequisites and the check results. Receipts are never overwritten; choose a new path when rerunning. See the [replayable example](examples/argument.md) for the full workflow and expected output.

Local MCP uses stdio by default:

```sh
mathematician-humanizer-mcp --resources .
```

### Hosted MCP

```text
https://mathematician-humanizer.proffitteoy.chatgpt.site/mcp
```

The service uses Streamable HTTP. Sites handles OAuth, so you do not need a separate model API key. The website is public, but MCP connections require authentication. Unauthenticated MCP requests receive OAuth discovery information.

The current source offers ten tools covering source parsing and rereading, proof-dependency checks, mathematical task routing, mathematical review receipts, writing measurements, scoped rewrite preparation, and candidate audits without a proof graph. See the [runtime guide](docs/architecture.md#工具与输入) for exact parameters and local interfaces.

Send a paper as `paper={"text":"Source text","format":"latex","source":"Source identifier"}` or supply an ordered `chunks` array. A paper can contain up to 2,000,000 Unicode code points, and the request has a separate 8 MiB limit. Extract PDFs locally and verify the equations before submitting text. The client and hosting platform handle requests under their respective policies.

## What the checks cover

The parser retains the source text and its positions. The model annotates dependencies; the program checks quotations, graph cycles, reading coverage, and review receipts. The calling model writes the explanation and final draft. Mathematical correctness still needs review of the argument itself.

Writing measurements describe the current draft. Display-math counts and sentence-pattern flags give editors things to check; they do not score the draft or identify its author. The pinned linguistic parser runs only locally. The [evaluation plan](docs/prompt-engineering.md#工程与行为评价) describes a blind reader study and ablation tests on three real papers.

## Documentation

| Document | Contents |
|---|---|
| [SKILL.md](SKILL.md) | Complete assistant workflow, writing rules, and examples |
| [Mathematical understanding protocol](references/mathematical-understanding.md) | MAR, pointers to the source text, and handoffs between stages |
| [Installation and runtime guide](docs/architecture.md) | Setup, tool parameters, input limits, and maintenance commands |
| [Prompt engineering](docs/prompt-engineering.md) | Stage requirements, reconstructing proof motivations, and evaluation methods |
| [Research on proof understanding](docs/proof-understanding-research.md) | Independent primary sources, method comparisons and limitations, and a Cauchy theorem case study |
| [Research and sources](docs/research.md) | Frozen statistics, rationale for the rules, and scope of the evidence |
| [Acceptance criteria](docs/ACCEPTANCE.zh.md) | Mathematical, editorial, and engineering checks |

## Development and feedback

When reporting a problem, include the smallest relevant source excerpt, what the intended reader knows, the output you got, and the passage that needs correction. For a mathematical error, point to the hypothesis, proof step, or source passage at issue.

```sh
python -m unittest discover -s tests -v
```

Maintainers should also verify the generated cards, documentation links, and example receipts. See the [runtime guide](docs/architecture.md#维护与发布) for hosted builds and cross-runtime checks.

## Attribution and licensing

The 26 editorial topics, their numbering and grouping, and parts of the general workflow are adapted from [Humanizer 3.1.0](https://github.com/blader/humanizer/tree/225a6f39ac85f76ee48dbad772ea4abe4ed6c9d8). This project adds the mathematical understanding protocol, measurement implementation, and examples. Reference math blogs are collectively referred to as **one of the mathematicians**.

**Original project material is licensed under the [MIT License](LICENSE).** Material reused or adapted from Humanizer remains subject to the [upstream MIT license and copyright notice](references/upstream-LICENSE.txt), which is included in distributions of the skill and site. Other third-party material is subject to its own stated terms.
