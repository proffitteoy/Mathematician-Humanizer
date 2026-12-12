"""Prepare offline comparisons and export anonymous reading, recall and transfer sheets."""
import argparse
import hashlib
import json
from pathlib import Path
import secrets
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from math_exposition.prompts import READER_GUIDANCE
from math_exposition.workflow import prepare_stage
from style_compiler.editorial import has_content

# Public development examples. The second task is for the reader alone.
CASES = [
    ("completion", "explanation",
     "我知道上确界的定义。递增有上界的实数列有上确界 L，从找到一项大于 L−ε 到证明收敛，中间少了什么？",
     "一列实数递减且下确界是 b。任给 ε>0，能保证从某一项起每一项都在 (b−ε,b+ε) 内吗？把这一步写完整。"),
    ("assumption", "derivation",
     "我学过有限子覆盖。请说明闭区间上处处为正的连续函数为何有一个统一的正下界，标清每个条件用在哪里。",
     "把定义域换成 (0,1]。指出原推导哪里需要重看，再判断结论是否仍成立。"),
    ("error", "practice",
     "这是我的证明尝试。请接着我的写法，找出有问题的第一步，给我一点能继续的提示。",
     "对实数列，若 aₙ² 趋于 4，能否断定 aₙ 收敛？给出理由。若再知道从某项起 aₙ<0 呢？"),
    ("comparison", "discovery",
     "我会用归纳法求前 n 个正奇数的和。另一个做法是每次在正方形相邻两边添一条 L 形边，把边长增加 1。只看这两种做法，后一种怎样让人想到结果？",
     "从一个单位小立方体出发，把边长逐次加一。第 k 步从边长 k−1 增至 k，需要添多少个小立方体？说说你怎样确定没有重复计算。"),
    ("transfer", "discovery",
     "我学过抽屉原理。给定 n 个整数，怎样想到取一段非空的连续项，使其和能被正整数 n 整除？",
     "一条路只有向东或向西的单位步。给定整条路线，怎样找出向东和向西步数相等的最长非空连续路段，或判断没有这样的路段？"),
]
ATTEMPT = {"question": "实数列满足 |aₙ| 趋于 1，能否推出 aₙ 收敛？",
           "response": "由反三角不等式，||aₙ|−1|≤|aₙ−1|。左边趋于零，所以右边也趋于零。于是 aₙ 趋于 1。"}


def prepare(output, repeats):
    skill = (ROOT / "SKILL.md").read_text(encoding="utf-8")
    jobs, prompts = {}, []
    for case, kind, request, probe in CASES:
        attempt = ATTEMPT if case == "error" else None
        task = prepare_stage(request=request, needs=[{"kind": kind, "reason": request}], attempt=attempt)
        guided = task["controller"] + "\n" + READER_GUIDANCE.get(task["stage"], task["instruction"])
        user = json.dumps({"request": request, "attempt": attempt}, ensure_ascii=False)
        context = request if not attempt else f"{attempt['question']}\n\n尝试：{attempt['response']}\n\n{request}"
        for condition, instructions in (("direct", ""), ("skill", skill), ("routed", guided),
                                        ("skill_routed", skill + "\n" + guided)):
            prompt = instructions + "\n本轮是离线讲解。只用题面和已有数学知识推导，不查外部资料。只给读者本轮需要的正文，不展示工作记录或配置。\n" + user
            digest = hashlib.sha256(prompt.encode()).hexdigest()
            for repeat in range(1, repeats + 1):
                job = secrets.token_hex(12)
                jobs[job] = {"case": case, "condition": condition, "repeat": repeat,
                             "prompt_sha256": digest, "context": context, "probe": probe}
                prompts.append({"id": job, "prompt": prompt})
    secrets.SystemRandom().shuffle(prompts)
    output.mkdir(parents=True, exist_ok=False)
    (output / "prompts.jsonl").write_text("".join(json.dumps(p, ensure_ascii=False) + "\n" for p in prompts), encoding="utf-8")
    (output / "plan.json").write_text(json.dumps(jobs, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"status": "planned_only", "jobs": len(jobs)}


def demo(output):
    """Two existing passages, with no implied model assignment or human rating."""
    jobs, replies = {}, []
    for name in ("argument.exposition.txt", "rewrite.final.txt"):
        jobs[name] = {
            "case": "least_squares", "condition": "published_example",
            "context": "实矩阵 A 和向量 b 已知。做最小二乘时，究竟什么是唯一的？",
            "probe": "用 (u+v, u+v) 拟合 (3,1)。你能确定哪些量？请给出所有使平方误差最小的系数对，并说明理由。",
        }
        replies.append({"id": name, "text": (ROOT / "examples" / name).read_text(encoding="utf-8")})
    return collect(output, jobs, replies)


def collect(output, jobs, replies):
    texts = {}
    for row in replies:
        job = row["id"]
        if job not in jobs or job in texts:
            raise ValueError("Unknown or duplicate job id")
        text = row.get("text")
        if ("text" in row) == ("error" in row):
            raise ValueError("Each job needs either text or an error")
        if "text" in row and not isinstance(text, str):
            raise ValueError("Provide text or record a failure")
        if "error" in row and not has_content(row["error"]):
            raise ValueError("Provide a reason for the failure")
        if has_content(text):
            texts[job] = text
        else:
            texts[job] = None
            jobs[job].update(status="failed", error=row.get("error", "empty_text"))
    output.mkdir(parents=True, exist_ok=False)
    for step in ("read", "recall", "apply"):
        (output / step).mkdir()
    delivered = [job for job, text in texts.items() if text is not None]
    secrets.SystemRandom().shuffle(delivered)
    for index, job in enumerate(delivered, 1):
        sample = f"sample-{index:03d}"
        record = jobs[job]
        record.update(status="delivered", sample=sample)
        record["text_sha256"] = hashlib.sha256(texts[job].encode()).hexdigest()
        sheets = {
            "read": record["context"] + "\n\n---\n\n" + texts[job],
            "recall": "请先合上刚才的讲解。用自己的话写下你记得的推理，写到哪里算哪里。\n\n"
                      "如果有一句话让你停了下来，当时你在想什么？也可以说说你先前就会的部分。",
            "apply": record["probe"] + "\n\n写下你实际尝试的做法。若中途看过提示，请注明在什么地方看了什么。",
        }
        for step, body in sheets.items():
            (output / step / f"{sample}.md").write_text(f"# {sample}\n\n{body}\n", encoding="utf-8", newline="")
    missing = [job for job in jobs if job not in texts]
    for job in missing:
        jobs[job]["status"] = "missing"
    (output / "private-key.json").write_text(json.dumps(jobs, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"status": "awaiting_readers" if delivered else "no_outputs", "jobs": len(jobs),
            "delivered": len(delivered), "failed": len(texts) - len(delivered), "missing": len(missing)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="New directory")
    parser.add_argument("--repeats", type=int, choices=range(1, 11))
    parser.add_argument("--demo", action="store_true", help="Export two existing least-squares examples for a trial")
    parser.add_argument("--plan", type=Path, help="Frozen plan.json to match against responses")
    parser.add_argument("--responses", type=Path, help="JSONL with id and either text or error")
    args = parser.parse_args()
    if bool(args.plan) != bool(args.responses) or sum(map(bool, [args.plan, args.repeats, args.demo])) > 1:
        parser.error("Choose --demo, --repeats, or --plan and --responses together")
    if args.demo:
        result = demo(args.output)
    elif args.plan:
        jobs = json.loads(args.plan.read_text(encoding="utf-8"))
        with args.responses.open(encoding="utf-8") as stream:
            result = collect(args.output, jobs, map(json.loads, stream))
    else:
        result = prepare(args.output, args.repeats or 1)
    print(json.dumps(result))
