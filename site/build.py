"""Build the stateless Worker from this exact checkout; no network or model calls."""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import unicodedata

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from math_reader.document import ALIASES, KINDS, parse_document
from math_reader.graph import CLAIM_KINDS, RELATIONS, reconstruct
from math_exposition.prompts import (CONTROLLER, PROMPTS, PROMPT_VERSION, PRACTICE_FEEDBACK, TASK_DEFAULTS,
                                     NEED_STAGES, KNOWLEDGE_STATES, WORKING_STAGES,
                                     REWRITE_COMMON, REWRITE_INSTRUCTIONS, REWRITE_REVIEW, REWRITE_RESEARCH, REWRITE_CITATIONS)
from math_exposition.workflow import ATTEMPT_SCHEMA, audit_rewrite, prepare_rewrite, prepare_stage
from style_compiler import __version__
from style_compiler.editorial import (CITATION, DISPLAY_ENV, DISPLAY_MATH_LIMIT, FEEDBACK_LOCATION_LIMIT, HEADING, REFERENCE, PRESENTATION_PATTERNS, apply_text_edits,
                                     PROTECTED, REWRITE_RULES, RULESET_VERSION, statistical_feedback)
from style_compiler.profiles import supported_surface_features, verified_research_input


def committed_bytes(commit, path):
    return subprocess.run(["git", "show", f"{commit}:{path}"], cwd=ROOT,
                          check=True, capture_output=True).stdout


def ranges(predicate):
    result, start = [], None
    for cp in range(0x110001):
        selected = cp < 0x110000 and predicate(chr(cp))
        if selected and start is None:
            start = cp
        elif not selected and start is not None:
            result.append([start, cp - 1])
            start = None
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "site")
    parser.add_argument("--require-clean", action="store_true", help="Reject uncommitted build inputs for a release export")
    args = parser.parse_args()
    output = args.output.resolve()
    if unicodedata.unidata_version != "15.0.0":
        raise ValueError("Build with Unicode 15.0.0 to preserve the frozen measurement instrument")
    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, check=True, capture_output=True, text=True).stdout.strip()
    paths = {"skill": "SKILL.md", "style": "references/mathematician-style.md",
             "statistics": "references/statistical-style.md", "license": "references/upstream-LICENSE.txt",
             "example": "examples/rewrite.md", "understanding": "references/mathematical-understanding.md",
             "original": "examples/rewrite.original.txt", "final": "examples/rewrite.final.txt"}
    inputs = [*paths.values(), "src", "site", "pyproject.toml", "examples/argument.tex", "examples/argument.annotations.json"]
    changes = subprocess.run(["git", "status", "--porcelain", "--untracked-files=normal", "--", *inputs],
                             cwd=ROOT, check=True, capture_output=True).stdout
    preview = bool(changes)
    if preview and args.require_clean:
        parser.error("Uncommitted Worker inputs. Commit the changes before a release export, or omit --require-clean for a preview.")

    def source_bytes(path):
        return (ROOT / path).read_bytes() if preview else committed_bytes(commit, path)

    pinned = {path: source_bytes(path) for path in paths.values()}
    documents = {key: pinned[path].decode("utf-8") for key, path in paths.items()}
    header = documents["skill"].replace("\r\n", "\n").partition("\n---\n")[0]
    if PROMPT_VERSION != __version__ or f'  version: "{__version__}"' not in header.splitlines():
        parser.error("SKILL.md, prompt and package versions must match")
    hashes = {path: hashlib.sha256(raw).hexdigest() for path, raw in pinned.items()}
    manifest = json.loads(committed_bytes(commit, "research/manifest.json"))
    raw = committed_bytes(commit, "research/results.json")
    research = verified_research_input("results.json", raw, manifest)["chinese_surface"]
    references = {r["feature_id"]: {s: r["train_domains"][s]["human_q10_q90"] for s in ("baike", "web")}
                  for r in supported_surface_features(research)}
    data = {"version": __version__, "commit": commit, "preview": preview, "repository": "https://github.com/proffitteoy/Mathematician-Humanizer",
            "paths": paths, "documents": documents, "hashes": hashes, "controller": CONTROLLER,
            "prompts": PROMPTS, "prompt_version": PROMPT_VERSION, "references": references,
            "practice_feedback": PRACTICE_FEEDBACK, "attempt_schema": ATTEMPT_SCHEMA,
            "need_stages": NEED_STAGES, "knowledge_states": KNOWLEDGE_STATES, "working_stages": WORKING_STAGES,
            "node_kinds": sorted(KINDS), "node_aliases": ALIASES,
            "relations": sorted(RELATIONS), "claim_kinds": sorted(CLAIM_KINDS),
            "reference_sha256": hashlib.sha256(raw).hexdigest(),
            "instrument": statistical_feedback("")["measurement"],
            "ln_ranges": ranges(lambda c: unicodedata.category(c)[0] in "LN"),
            "space_ranges": ranges(str.isspace), "digit_ranges": ranges(str.isdigit),
            "decimal_ranges": ranges(lambda c: unicodedata.category(c) == "Nd"),
            "empty_ranges": ranges(lambda c: c.isspace() or unicodedata.category(c) in {"Cc", "Cf", "Cs"}),
            "protected_pattern": PROTECTED.pattern, "display_math_limit": DISPLAY_MATH_LIMIT, "feedback_location_limit": FEEDBACK_LOCATION_LIMIT,
            "display_env_pattern": DISPLAY_ENV.pattern, "presentation_patterns": PRESENTATION_PATTERNS,
            "citation_pattern": CITATION.pattern, "heading_pattern": HEADING.pattern, "reference_pattern": REFERENCE.pattern,
            "rewrite_rules": REWRITE_RULES, "ruleset_version": RULESET_VERSION,
            "task_defaults": TASK_DEFAULTS, "rewrite_instructions": REWRITE_INSTRUCTIONS,
            "rewrite_common": REWRITE_COMMON, "rewrite_review": REWRITE_REVIEW,
            "rewrite_research": REWRITE_RESEARCH, "rewrite_citations": REWRITE_CITATIONS}
    output.mkdir(parents=True, exist_ok=True)
    (output / "dist/server").mkdir(parents=True, exist_ok=True)
    (output / "dist/.openai").mkdir(parents=True, exist_ok=True)
    hosting_path = output / ".openai/hosting.json"
    if not hosting_path.exists():
        hosting_path.parent.mkdir(parents=True, exist_ok=True)
        hosting_path.write_text(json.dumps({"project_id": "appgprj_6ac4a1336bac81918aad9da3e140ebf2", "capabilities": ["mcp"]}, indent=2)+"\n", encoding="utf-8")
    hosting = json.loads(hosting_path.read_text(encoding="utf-8"))
    if hosting.get("project_id") != "appgprj_6ac4a1336bac81918aad9da3e140ebf2" or "mcp" not in hosting.get("capabilities", []):
        raise ValueError("Use the existing Mathematician Humanizer Site identity and MCP capability")
    html = (ROOT / "site/index.html").read_text(encoding="utf-8").replace("__SOURCE_SHA__", commit).replace("__SOURCE_SHORT__", commit[:7]).replace("__VERSION__", __version__)
    html = html.replace("__SOURCE_LABEL__", "工作区预览，基于" if preview else "发布自")
    source = (ROOT / "site/worker.mjs").read_text(encoding="utf-8")
    source = source.replace("// BUILD_DATA", "const DATA = " + json.dumps(data, ensure_ascii=False) + ";\nconst HTML = " + json.dumps(html, ensure_ascii=False) + ";", 1)
    (output / "dist/server/index.js").write_text(source, encoding="utf-8", newline="\n")
    (output / "dist/.openai/hosting.json").write_text(json.dumps(hosting, indent=2)+"\n", encoding="utf-8")
    if output != ROOT / "site":
        for path in paths.values():
            dest = output / "upstream" / path
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(pinned[path])
    provenance = {"repository": data["repository"], "commit": commit, "preview": preview, "version": data["version"],
                  "prompt_version": PROMPT_VERSION, "unicode_version": unicodedata.unidata_version, "sha256": hashes}
    (output / "source-manifest.json").write_text(json.dumps(provenance, ensure_ascii=False, indent=2)+"\n", encoding="utf-8", newline="\n")
    paper = {"text": source_bytes("examples/argument.tex").decode(), "format": "latex", "source": "fixture"}
    doc = parse_document(**paper)
    annotations = json.loads(source_bytes("examples/argument.annotations.json"))
    fixtures = [{"text": text, "expected": statistical_feedback(text)} for text in ["", "\ufeff甲。\r\n乙乙。😀", "A. Smith has 3.14.\n甲乙！丙丙丙？", "\u001c甲。\n\U0002ebf0乙。", "。\n".join("甲" * (i+1) for i in range(25)),
        "😀你可能会问，为什么要投影？这不是技巧，而是关键。\n$$a=b$$\n\\[c=d\\]\n$e=f$\n\\begin{equation}g=h\\end{equation}",
        "```tex\n$$code$$\n你可能会问，为什么？\n```\n> 这不是判断，而是引文。\n若 $x>0$，有 $x^2>0$。",
        "😀条件成立。\r\n\r\n😀条件成立。\r\n> 😀条件成立。\r\n`😀条件成立。`",
        "\u001c甲。\u001c\r\n甲。\r\n\ufeff甲。"]]
    goldens = {"statistics": fixtures, "example": {"paper": paper, "document": doc, "annotations": annotations, "graph": reconstruct(doc, annotations)},
               "parsing": [{"paper": {"text": text, "format": fmt, "source": "fixture"}, "expected": parse_document(text, fmt, "fixture")}
                           for text, fmt in [("\ufeff😀\r\n"+paper["text"], "latex"), ("# Results\n```tex\nTheorem fake\n```\n**Theorem 1.** X.\nProof. Y.\n# Next\nZ.", "markdown"), ("定理1：结论。\n证明：理由。", "text"),
                                             (r"\begin{thm*}\label{t}X.\end{thm*}\begin{证明}Y.\end{证明}", "latex")]]}
    request = "从一个可手算例子理解当前数学目标😀，再核查推广。"
    task_inputs = [
        {"request": request, "needs": [{"kind": "discovery", "reason": "这一步是怎样想到的"}]},
        {"request": request, "needs": [{"kind": "practice", "reason": "我想独立试做"}]},
        {"request": request, "attempt": {"question": "另一个解呢？", "response": "[[1,0]]\r\n😀", "hint": "观察核"}},
        {"request": request, "attempt": None},
        {"request": request, "stage": "practice", "attempt": {"question": "给出一个例子", "response": "null"}},
        {"request": request},
        {"request": request, "needs": [{"kind": "background", "reason": "先补商空间的一个算例"}],
         "learner_state": [{"concept": "商空间", "status": "encountered", "evidence": "本次见过定义，未确认能独立运用", "observed_at": "2026-12-09"}]},
        {"request": request, "needs": [{"kind": "verification", "reason": "先检查计算"}, {"kind": "source", "reason": "再核对资料"}]},
        {"request": request, "needs": [{"kind": "source", "reason": "补查当前定义的适用条件"}]},
        {"request": request, "needs": [{"kind": "expression", "reason": "修订已有说明的一段文字"}]},
        {"request": request, "stage": "derive", "needs": [{"kind": "background", "reason": "保留后续背景问题"}], "paper": paper},
    ]
    incomplete = copy.deepcopy(annotations)
    incomplete["coverage"]["n4"]["status"] = "gap"
    task_inputs.append({"request": request, "paper": paper, "annotations": incomplete,
                        "needs": [{"kind": "explanation", "reason": "先讲清已经计算的局部点，保留推广缺口"}]})
    task_inputs.append({"request": request, "paper": paper, "annotations": incomplete,
                        "needs": [{"kind": "practice", "reason": "继续原题"}],
                        "attempt": {"question": "拟合向量唯一吗？", "response": "投影唯一，系数也唯一。"}})
    goldens["tasks"] = [{"arguments": item, "expected": prepare_stage(document=doc if "paper" in item else None,
                         **{key: value for key, value in item.items() if key != "paper"})} for item in task_inputs]
    rewrite_cases = [
        ("😀我们要证明的不是逐点收敛，而是一致收敛。", "😀我们要证明的不是逐点收敛，而是一致收敛。", {}),
        ("为什么下面的证明需要紧性？", "为什么下面的证明需要紧性？", {}),
        ("结论成立。", "首先，让我们深入探讨这一重要而复杂的问题。需要指出的是，这不仅仅是一个技术细节，而是一个至关重要的理论突破。接下来，我们将逐步揭示其深层本质。", {}),
        ("若所有对象满足条件，则结论成立[1]。", "若部分对象满足条件，则结论成立[1]。", {"locks": ["所有"]}),
        (r"若 $x>0$，结论成立\cite[p. 2]{a}。", r"若 $x\geq0$，结论成立\cite{b}。", {}),
        (r"\begin{align}a&=b\end{align}", r"\begin{align}a&=c\end{align}", {}),
        ("见[1]。", "见[1]及[2]。", {"research": "required", "citation_policy": "add_verified"}),
        ("见[1]。", "见[1]及[2](https://example.org/source)。", {"research": "required", "citation_policy": "add_verified"}),
        ("见[1]。", "见[2]。", {"citation_policy": "add_verified"}),
        ("```tex\r\n为什么？\r\n```\r\n> 不是口号，而是引文。\r\n“你可能会问，为什么？”", "```tex\r\n为什么？\r\n```\r\n> 不是口号，而是引文。\r\n“你可能会问，为什么？”", {}),
        ("# 为什么需要条件？\n给出条件。", "# 为什么需要条件？\n给出条件。", {}),
        ("说明。", "😀不仅有条件\r而且有结论。", {}),
        ("见[١]。", "见[٢]。", {}),
        ("见 https://example.org/a\u0085说明。", "见 https://example.org/a\u0085解释。", {}),
        ("不是" + "`😀`" * 30 + "而是具体对象。", "不是" + "`😀`" * 30 + "而是具体对象。", {}),
        ("正文。", "正文。\n> 参见[2]。", {"task": "explain"}),
        ("正文。", "正文。参见“其他结果[2]”。", {"task": "explain"}),
        ("正文。", "正文。\n> 参见[2]。", {"task": "explain", "citation_policy": "add_verified"}),
        ("正文。", "正文。\n> 新结论成立[2]。", {"citation_policy": "add_verified"}),
        ("正文。", "正文。[2]", {"citation_policy": "add_verified"}),
        ("正文。", "正文。\n> 见 https://example.org/source", {"task": "explain"}),
        ("正文。", "正文。用 `a[2]` 表示。", {"task": "explain"}),
        ("正文。", "正文。", {"research": "required", "citation_policy": "add_verified"}),
        ("正文。", "正文。", {"task": "research", "research": "off"}),
        ("正文。", "\ufeff", {}),
        ("正文。", "\u001c", {}),
        ("正文。", "\u200b", {}),
        ("说明。", "İn conclusion, compactness matters.", {}),
        ("Intro\r> Source", "Intro\r> Altered", {}),
        ("Intro.\r> Why does it hold?\nProof.", "Intro.\r> Why does it hold?\nProof.", {}),
        ("Intro.\u2028# Why does it hold?\nProof.", "Intro.\u2028# Why does it hold?\nProof.", {}),
        ("> Source", "> Source\n\nText.", {"task": "explain"}),
        ("> Source\n# Why compactness?\nText.", "> Source\n# Why compactness?\nText.", {}),
        ("Before.\n\n    return 1\n\nAfter.", "Before.\n\n    return 2\n\nAfter.", {}),
        ("Call `f(x,\n y)`.", "Call `f(x,\n z)`.", {}),
        ("```py\nx=1", "```py\nx=2", {}),
        ("[p](https://example.org/Series_(A)_proof)", "[p](https://example.org/Series_(A)_other)", {}),
        ("[p](../proof_(A(B)).md)", "[p](../proof_(A(C)).md)", {}),
        ("[p](<proof A.md>)", "[p](<proof B.md>)", {}),
        ("见 https://example.org。随后取极限。", "见 https://example.org。最后取极限。", {}),
        ("数学解释。", "条件说明了结论的范围。", {"task": "explain"}),
        ("Texte grec αβ.", "Texte grec αβ.", {"language": "preserve", "reader": "specialist"}),
        ("若 $x>0$。", "若 $x>0$，则 $x^2>0$。", {"task": "explain"}),
        ("若 $x>0$。", "只有 $x^2>0$。", {"task": "explain"}),
        ("检查证明。", "这一步缺少一致有界条件。", {"task": "proof_audit"}),
        ("比较方法。", "已读来源的条件不同，比较时需要保留差异。", {"task": "research"}),
    ]
    goldens["rewrites"] = []
    for original, candidate, options in rewrite_cases:
        prepared = prepare_rewrite(original, **options)
        policy = prepared["task_policy"]
        unreviewed = audit_rewrite(original, candidate, policy)
        review = {k: unreviewed[k] for k in ("original_sha256", "candidate_sha256", "policy_sha256", "ruleset_version")}
        review.update(kind="model_self_review", checks=[{"id": key, "status": "pass", "start": 0, "end": len(candidate), "quote": candidate,
            "reason": "Synthetic protocol fixture only; not a writing-quality or mathematical assessment",
            **({"sources": [{"url": "https://example.org/source", "read_scope": "Synthetic fixture", "supports": "Protocol only"}]} if key == "source_review" else {})}
            for key in policy["required_checks"] if key != "protected_content"],
            decisions=[{"finding_id": f["id"], "status": "retain", "reason": "Synthetic contextual decision for parity testing only"} for f in unreviewed["review_findings"]])
        goldens["rewrites"].append({"original": original, "candidate": candidate, "options": options, "prepared": prepared,
            "policy": policy, "unreviewed": unreviewed, "review": review, "reviewed": audit_rewrite(original, candidate, policy, review)})
    text = "😀甲。\r\n乙。"
    edits = [{"start": 1, "end": 2, "quote": "甲", "replacement": "甲甲", "reason": "Synthetic first edit"},
             {"start": 5, "end": 6, "quote": "乙", "replacement": "丙", "reason": "Synthetic second edit"}]
    base = hashlib.sha256(text.encode()).hexdigest()
    goldens["patches"] = []
    for patch in [{"base_sha256": base, "edits": edits}, {"base_sha256": "stale", "edits": edits},
                  {"base_sha256": base, "edits": []}, {"base_sha256": base, "edits": edits[::-1]},
                  {"base_sha256": base, "edits": [dict(edits[0], quote="wrong")]},
                  {"base_sha256": base, "edits": [edits[0], dict(edits[1], start=1)]},
                  {"base_sha256": base, "edits": [dict(edits[0], start=0, end=0, quote="", replacement="前言：")]}]:
        fixture = {"text": text, "patch": patch}
        try:
            fixture["expected"] = apply_text_edits(text, patch)
        except ValueError:
            fixture["error"] = True
        goldens["patches"].append(fixture)
    (output / "goldens.json").write_text(json.dumps(goldens, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    if output != ROOT / "site":
        (output / "data.json").write_text(json.dumps(data, ensure_ascii=False, allow_nan=False), encoding="utf-8", newline="\n")
        for name in ("worker.mjs", "test.mjs", "index.html", "build.mjs"):
            shutil.copyfile(ROOT / "site" / name, output / name)
        (output / "package.json").write_text(json.dumps({"name": "mathematician-humanizer-mcp", "version": __version__, "private": True, "type": "module", "scripts": {"build": "node build.mjs", "test": "node --test test.mjs"}}, indent=2)+"\n", encoding="utf-8")
        (output / "README.md").write_text(
            f"# Mathematician Humanizer v2\n\nStateless Site MCP Worker, version {__version__}.\n\n"
            f"{'Local preview based on' if preview else 'Exported from'} {data['repository']}/tree/{commit}. The canonical source and Python/Worker parity tests live in site/ in that repository.\n\n"
            "Run `node build.mjs` then `node --test test.mjs`. The build verifies pinned upstream hashes and does not fetch source.\n\n"
            "Ten tools cover mathematical task routing, scoped rewrite preparation, candidate audits, source parsing, exact source windows, evidence-bound DAG/MAR and actual surface measurement. prepare_explanation_task accepts a request without a paper and follows dependency-ordered needs; dated learner records are caller-reported, not proficiency certification. Source-bound calls carry original text or ordered chunks; manuscripts and learner memory are not stored.\n\n"
            "Final-article presentation feedback counts standalone math blocks (default limit: 3) and flags staged questions or habitual not-X-but-Y turns. Local learning and calculations use the detail needed by the current step. Inline equations are preferred; real questions, substantive contrasts and protected mathematics require contextual review.\n\n"
            "Literature tasks can start before proof annotations and revisit evidence gaps. The calling assistant performs actual search and reading, deduplicates works, and compares mechanisms and limits; the Worker does not contain a search engine. Proof plans explain subgoals and interfaces, and prose paragraphs follow complete units of argument.\n\n"
            "No proof certification, background model calls or author/quality scores. PDF and fixed linguistic parsers remain local. Full upstream MIT notice is preserved under upstream/references/.\n", encoding="utf-8", newline="\n")
    print(json.dumps({"output": str(output), "version": data["version"], "preview": preview,
                      "source_commit": None if preview else commit, "base_commit": commit, "documents": len(paths)}))


if __name__ == "__main__":
    main()
