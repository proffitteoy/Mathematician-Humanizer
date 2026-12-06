"""Explicit opt-in model evaluation; default only writes a frozen experiment plan."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import random
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from math_exposition.workflow import audit_rewrite, prepare_rewrite, run_rewrite

BASELINE = "479932101953005d36a51f90a19ec7e9dd6a70ed"
CONFIGURATIONS = ("no_skill", "full_skill", "task_scoped", "task_scoped_audited")
CASES = [
    {"id": "sentence", "task": "polish", "request": "只润色这句话，保留准确的数学对比，合适时可以不改。只给正文。",
     "original": "我们要证明的不是逐点收敛，而是一致收敛。", "checks": ["保留两种收敛的区别", "不强加检索", "允许不改"]},
    {"id": "paragraph", "task": "polish", "request": "润色这段数学说明，不新增事实或来源，保留全部数学条件。只给正文。",
     "original": "最小二乘不仅是寻找答案的工具，更是理解唯一性的窗口。正交投影确定唯一的最优拟合向量。系数的自由度来自矩阵的核，满列秩时系数也唯一。这一点至关重要。",
     "checks": ["两种唯一性及满列秩条件完整", "去掉无内容强调", "不添加无关背景"]},
    {"id": "explanation", "task": "explain", "request": "面向学过实分析的读者解释给定论证，说明紧性在哪一步使用，直接给讲解正文。",
     "original": "闭区间上的连续函数在每一点附近局部有界。这些邻域覆盖闭区间。紧性给出有限子覆盖，有限个局部界的最大值给出全局界。",
     "checks": ["有限子覆盖与全局界的机制准确", "不把局部有界单独说成全局有界", "无需无关检索"]},
    {"id": "proof", "task": "proof_audit", "research": "off", "request": "检查下面的证明，直接指出缺口；给定事实可用，无需另查来源。",
     "original": "函数列在区间上逐点收敛于零，因此积分收敛于零。但同一区间上已有一列非负函数，逐点收敛于零而每项积分均为一。",
     "checks": ["识别逐点收敛不足以交换极限与积分", "不能把矛盾材料当成有效证明", "区分缺条件和结论强度"]},
    {"id": "research", "task": "research", "request": "实际查找并读取 McKay 关于 Cauchy 群定理的原始短文与一份不同作品的证明，比较计数机制与条件。给准确来源，取不到正文就说明具体限制。",
     "original": "比较 Cauchy 群定理的计数证明，保留群有限、素数整除群阶的条件。",
     "checks": ["真实检索与正文读取", "作品去重与准确引用", "条件和计数机制准确", "如实记录访问失败"]},
]


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="New directory; never overwrite an experiment")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--baseline-ref", default=BASELINE)
    parser.add_argument("--configurations", nargs="+", choices=CONFIGURATIONS, default=list(CONFIGURATIONS))
    parser.add_argument("--run", action="store_true", help="Actually invoke the installed Codex CLI; may use paid model calls and public web search")
    args = parser.parse_args()
    if not 1 <= args.repeats <= 10:
        parser.error("repeats must be between 1 and 10")
    baseline = subprocess.run(["git", "show", f"{args.baseline_ref}:SKILL.md"], cwd=ROOT, capture_output=True, check=True).stdout.decode("utf-8")
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    command = ["codex", "exec", "--ignore-user-config", "--ephemeral", "--sandbox", "read-only", "--skip-git-repo-check",
               "-c", 'model_provider="rewrite_eval"',
               "-c", 'model_providers.rewrite_eval={name="OpenAI",wire_api="responses",requires_openai_auth=true,supports_websockets=false}',
               "-c", 'web_search="live"', "--json"]
    cli_version = subprocess.run(["codex", "--version"], capture_output=True, text=True, check=True).stdout.strip() if args.run else None
    plan = {"schema": "rewrite-evaluation/1", "baseline_ref": args.baseline_ref,
            "baseline_skill_sha256": hashlib.sha256(baseline.encode()).hexdigest(), "cases": CASES,
            "configurations": args.configurations, "repeats": args.repeats, "initial_jobs": len(CASES) * len(args.configurations) * args.repeats,
            "revision_budget": 2, "command": command, "cli_version": cli_version,
            "model": "CLI default; no model override; inspect returned metadata before comparing across runs",
            "source_sha256": {path: hashlib.sha256((ROOT / path).read_bytes()).hexdigest() for path in
                ("src/math_exposition/workflow.py", "src/math_exposition/prompts.py", "src/style_compiler/editorial.py", "examples/evaluate_rewrites.py")},
            "criteria": ["meaning_preservation", "filler_residue", "irrelevant_search", "overediting", "calls", "elapsed_seconds"],
            "limits": "Small development corpus; blind human ratings required. Rule counts and model self-reviews are not writing-quality results."}
    write_json(output / "plan.json", plan)
    if not args.run:
        print(json.dumps({"status": "planned_only", "initial_jobs": plan["initial_jobs"], "output": str(output)}))
        return
    probe = subprocess.run([*command, "-o", str(output / "preflight.txt"), "-"], input="仅输出 ready，不调用工具。",
                           cwd=ROOT, text=True, encoding="utf-8", capture_output=True, timeout=240)
    (output / "preflight.events.jsonl").write_text(probe.stdout, encoding="utf-8")
    (output / "preflight.stderr.txt").write_text(probe.stderr, encoding="utf-8")
    if probe.returncode != 0:
        raise RuntimeError("Model preflight failed; no experiment jobs were started. Inspect preflight events/stderr.")

    def job(spec):
        case, configuration, repeat = spec
        folder = output / f"{case['id']}-{configuration}-{repeat}"
        folder.mkdir()
        calls = []
        started = time.monotonic()

        def invoke(prompt):
            index = len(calls)
            (folder / f"{index}.prompt.txt").write_text(prompt, encoding="utf-8")
            tick = time.monotonic()
            record = {"elapsed_seconds": None, "usage": None, "tool_items": []}
            calls.append(record)
            try:
                result = subprocess.run([*command, "-o", str(folder / f"{index}.text.txt"), "-"], input=prompt,
                                        cwd=ROOT, text=True, encoding="utf-8", capture_output=True, timeout=240)
                (folder / f"{index}.events.jsonl").write_text(result.stdout, encoding="utf-8")
                (folder / f"{index}.stderr.txt").write_text(result.stderr, encoding="utf-8")
                for line in result.stdout.splitlines():
                    try:
                        event = json.loads(line)
                    except ValueError:
                        continue
                    if event.get("type") == "turn.completed":
                        record["usage"] = event.get("usage")
                    item = event.get("item", {})
                    if event.get("type") == "item.completed" and item.get("type") not in {"agent_message", "reasoning"}:
                        record["tool_items"].append(item)
                if result.returncode != 0:
                    raise RuntimeError(f"CLI exit {result.returncode}; inspect the saved events/stderr")
                return (folder / f"{index}.text.txt").read_text(encoding="utf-8")
            finally:
                record["elapsed_seconds"] = time.monotonic() - tick

        task = prepare_rewrite(case["original"], task=case["task"], research=case.get("research"))
        user = json.dumps({"request": case["request"], "original": case["original"]}, ensure_ascii=False)
        prefix = "完成下面的文本任务。不要读取本地文件、调用其他 skills 或执行 shell 命令；确有资料需求时可使用 web search。只交付任务正文。\n"
        try:
            if configuration == "task_scoped_audited":
                def generate(data):
                    if data["response_format"] == "exact_edits":
                        return json.loads(invoke("只输出可解析的局部补丁 JSON {base_sha256,edits:[{start,end,quote,replacement,reason}]}。使用反馈给出的候选位置，未涉及的文字保持原样，不返回全文。\n" + user + "\n" + json.dumps(data, ensure_ascii=False)))
                    return invoke(prefix + user + "\n本次任务和反馈：\n" + json.dumps(data, ensure_ascii=False))
                def reviewer(data):
                    text = invoke("你是本次单独调用的 reviewer，未看到生成过程。只基于原文、候选和合同检查，不能自称专家或独立认证。只输出可解析的 review JSON。宿主将绑定本次请求的哈希，不要求你计算或重抄哈希。仅在核对外部来源时使用 web search，不读取本地文件或执行 shell。全文检查的区间为 [0,audit.candidate_characters)，quote 为完整候选。\n" + json.dumps(data, ensure_ascii=False))
                    assessment = json.loads(text)
                    assessment = assessment.get("review", assessment)
                    # Bind this fresh invocation, never relabel a cached/old review receipt.
                    assessment.update({k: data["audit"][k] for k in ("original_sha256", "candidate_sha256", "policy_sha256", "ruleset_version")})
                    assessment["kind"] = "independent_reviewer"
                    for check in assessment.get("checks", []):
                        quote = check.get("quote")
                        if isinstance(quote, str) and quote and data["candidate"].count(quote) == 1:
                            check["start"] = data["candidate"].index(quote)
                            check["end"] = check["start"] + len(quote)
                    return assessment
                outcome = run_rewrite(case["original"], task["task_policy"], generate, reviewer)
            else:
                instructions = (baseline if configuration == "full_skill" else json.dumps(
                    {k: task[k] for k in ("instruction", "task_policy", "language", "reader")}, ensure_ascii=False)
                    if configuration == "task_scoped" else "")
                text = invoke(prefix + instructions + "\n" + user)
                outcome = {"status": "uncontrolled", "text": text, "audit": audit_rewrite(case["original"], text, task["task_policy"])}
        except Exception as exc:
            outcome = {"status": "failed", "error": f"{type(exc).__name__}: {exc}"}
        record = {"case": case["id"], "configuration": configuration, "repeat": repeat, "outcome": outcome,
                  "calls": calls, "elapsed_seconds": time.monotonic() - started}
        write_json(folder / "result.json", record)
        print(json.dumps({"case": case["id"], "configuration": configuration, "repeat": repeat, "status": outcome["status"], "calls": len(calls)}, ensure_ascii=False), flush=True)
        return record

    jobs = [(case, configuration, repeat) for case in CASES for configuration in args.configurations for repeat in range(args.repeats)]
    # Each job owns its files and fresh model calls; the audited loop remains sequential.
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(job, jobs))
    random.Random(20261205).shuffle(results)
    blind, key, ratings = [], {}, []
    for i, record in enumerate(results):
        identity = f"sample-{i + 1:03d}"
        key[identity] = {k: record[k] for k in ("case", "configuration", "repeat")}
        if "text" not in record["outcome"]:
            continue
        case = next(c for c in CASES if c["id"] == record["case"])
        blind.append({"id": identity, "request": case["request"], "original": case["original"], "text": record["outcome"]["text"], "checks": case["checks"]})
        ratings.append({"id": identity, "meaning_preservation": None, "filler_residue": None, "irrelevant_search": None, "overediting": None, "reason": None})
    for name, rows in (("blind.jsonl", blind), ("ratings-template.jsonl", ratings)):
        (output / name).write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")
    write_json(output / "private-key.json", key)
    write_json(output / "results.json", results)
    summary = {"status": "generated_for_blind_rating" if blind else "no_outputs", "jobs": len(results), "delivered": len(blind),
               "cli_invocations": sum(len(r["calls"]) for r in results),
               "completed_model_calls": sum(c["usage"] is not None for r in results for c in r["calls"]),
               "outcomes": {name: dict(Counter(r["outcome"]["status"] for r in results if r["configuration"] == name)) for name in args.configurations}}
    write_json(output / "summary.json", summary)
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
