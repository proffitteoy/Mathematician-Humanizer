import copy
import json
from pathlib import Path
import unittest

from math_reader.document import parse_document
from math_reader.graph import reconstruct
from math_exposition.prompts import PRACTICE_FEEDBACK, PROMPTS
from math_exposition.workflow import audit_exposition, audit_rewrite, prepare_rewrite, prepare_stage, resolve_task_policy, run_rewrite
from style_compiler.contracts import text_hash
from style_compiler.editorial import apply_text_edits, compact_feedback, statistical_feedback
from test_math_reader import PAPER, anchor, annotations


ROOT = Path(__file__).resolve().parents[1]
DRAFT = "先在像空间中寻找最优拟合向量。正交投影保证它唯一。再求这个向量的全部原像，系数的自由度来自核。"


def rewrite_review(original, candidate, policy, status="pass"):
    receipt = audit_rewrite(original, candidate, policy)
    return {**{k: receipt[k] for k in ("original_sha256", "candidate_sha256", "policy_sha256", "ruleset_version")},
            "kind": "model_self_review", "checks": [
                {"id": key, "status": status, "start": 0, "end": len(candidate), "quote": candidate,
                 "reason": "Synthetic protocol fixture; not an independent content review"}
                for key in policy["required_checks"] if key != "protected_content"],
            "decisions": [{"finding_id": f["id"], "status": "retain", "reason": "This source contrast/question carries concrete mathematical information"}
                          for f in receipt["review_findings"]]}


class TaskRoutingTests(unittest.TestCase):
    def test_one_problem_can_move_between_actions_without_a_paper(self):
        request = "从小例子理解一个商空间，再核查推广中的缺口。"
        self.assertEqual(prepare_stage(request=request)["stage"], "plan")
        steps = [("background", "example"), ("derivation", "derive"), ("verification", "verify"),
                 ("explanation", "teach"), ("discovery", "discover"), ("practice", "practice"),
                 ("source", "literature"), ("background", "example")]
        for kind, expected in steps:
            with self.subTest(kind=kind):
                task = prepare_stage(request=request, needs=[{"kind": kind, "reason": "当前子目标仍有具体缺口"}])
                self.assertEqual(task["stage"], expected)
                self.assertEqual(task["request"], request)
                self.assertIsNone(task["document_id"])
                self.assertNotIn("reconstruction", task)
                self.assertIn("not final manuscript", task["output_scope"])
        edit = prepare_stage(request=request, needs=[{"kind": "expression", "reason": "修正刚才解释的一段文字"}])
        self.assertEqual(edit["handoff"]["tool"], "prepare_mathematical_rewrite")

    def test_routing_follows_dependency_order_and_explicit_actions(self):
        needs = [{"kind": "verification", "reason": "先检查算例"}, {"kind": "source", "reason": "再核对外部推广"}]
        task = prepare_stage(request="论文、润色和证明这些词不决定动作。", needs=needs)
        self.assertEqual(task["stage"], "verify")
        self.assertEqual(task["routing"]["basis"], "first_declared_need")
        self.assertEqual(prepare_stage(request="同一个目标", needs=needs[::-1])["stage"], "literature")
        self.assertEqual(prepare_stage("derive", request="同一个目标", needs=needs)["stage"], "derive")
        needs[0]["reason"] = "调用后改动"
        self.assertEqual(task["routing"]["needs"][0]["reason"], "先检查算例")

    def test_practice_uses_actual_reply_without_updating_reported_knowledge(self):
        request = "自己试着恢复系数"
        state = [{"concept": "核", "status": "encountered", "evidence": "读过定义", "observed_at": "2026-12-12"}]
        need = [{"kind": "practice", "reason": "我来试一个变式"}]
        first = prepare_stage(request=request, learner_state=state, needs=need)
        self.assertEqual(first["instruction"], PROMPTS["practice"])
        self.assertNotIn("attempt", first)
        reply = {"question": "有几个解？", "response": "只有 (1,0)\r\n😀", "hint": "已给等式 x+y=1"}
        task = prepare_stage(request=request, learner_state=state, attempt=reply)
        self.assertEqual(task["routing"]["basis"], "learner_attempt")
        self.assertEqual(task["stage"], "practice")
        self.assertEqual(task["instruction"], PRACTICE_FEEDBACK)
        self.assertEqual(task["learner_state"], first["learner_state"])
        self.assertEqual(task["attempt"], reply)
        reply["response"] = "改写"
        self.assertEqual(task["attempt"]["response"], "只有 (1,0)\r\n😀")
        self.assertEqual(prepare_stage(request=request, needs=need, attempt=reply)["routing"]["basis"], "first_declared_need")
        self.assertEqual(prepare_stage(request=request, attempt=None)["stage"], "plan")

    def test_practice_does_not_infer_answers_or_override_other_actions(self):
        reply = {"question": "举例", "response": "😀" * 30000}
        self.assertEqual(prepare_stage("practice", request="试做", attempt=reply)["attempt"], reply)
        for invalid in ([], {}, {"question": "题"}, dict(reply, response="\u200b"), dict(reply, hint=None),
                        dict(reply, response=2), dict(reply, grade=True), dict(reply, response=reply["response"] + "x")):
            with self.assertRaises(ValueError):
                prepare_stage(request="试做", attempt=invalid)
        with self.assertRaises(ValueError):
            prepare_stage("teach", request="讲解", attempt=reply)
        with self.assertRaises(ValueError):
            prepare_stage(request="核查", needs=[{"kind": "verification", "reason": "待核"}], attempt=reply)

    def test_discovery_and_practice_keep_existing_open_issues(self):
        doc = parse_document(PAPER)
        data = annotations(doc)
        data["coverage"]["n4"]["status"] = "gap"
        for stage in ("discover", "practice"):
            task = prepare_stage(stage, doc, data)
            self.assertIn("proof_gap", [f["id"] for f in task["reconstruction"]["findings"]])
            self.assertIn("not final manuscript", task["output_scope"])
            self.assertNotIn("audit", task)

    def test_learner_records_need_evidence_and_real_dates(self):
        learner = {"concept": "商空间", "status": "encountered", "evidence": "用户说见过定义，尚未确认能运用", "observed_at": "2026-12-09"}
        task = prepare_stage(request="解释商空间", learner_state=[learner])
        self.assertEqual(task["learner_state"], [learner])
        learner["status"] = "independent"
        self.assertEqual(task["learner_state"][0]["status"], "encountered")
        for change in ({"evidence": ""}, {"status": "mastered"}, {"observed_at": "2026-02-30"},
                       {"observed_at": "20261209"}, {"observed_at": "0000-01-01"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                prepare_stage(request="解释商空间", learner_state=[dict(learner, **change)])

    def test_source_contracts_cannot_be_faked_by_no_paper_tasks(self):
        for stage in ("structure", "proof", "motivation", "exposition", "mathematical_audit", "editorial"):
            with self.subTest(stage=stage), self.assertRaisesRegex(ValueError, "original document"):
                prepare_stage(stage, request="没有论文原文")
        for kwargs in ({}, {"request": "\u200b"}, {"request": "目标", "annotations": {}},
                       {"request": "目标", "known_nodes": ["n1"]}, {"request": "目标", "needs": [{"kind": "background"}]},
                       {"request": "目标", "needs": [{"kind": [], "reason": "错误类型"}]}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                prepare_stage(**kwargs)

    def test_local_teaching_retains_gaps_and_final_manuscript_still_blocks(self):
        document = parse_document(PAPER)
        data = annotations(document)
        data["coverage"]["n4"]["status"] = "gap"
        task = prepare_stage(document=document, annotations=data, request="先解释已经算清的局部例子",
                             needs=[{"kind": "explanation", "reason": "先讲清这个例子，保留推广缺口"}],
                             learner_state=[{"concept": "投影", "status": "independent", "evidence": "本次完成了一个计算", "observed_at": "2026-12-09"}])
        self.assertEqual(task["stage"], "teach")
        self.assertTrue(task["reconstruction"]["findings"])
        self.assertIn("n4", task["explanation_order"])
        self.assertNotIn("presentation_policy", task)
        with self.assertRaises(ValueError):
            prepare_stage("exposition", document, data)
        wrong = copy.deepcopy(data)
        wrong["edges"][0]["evidence"][0]["quote"] = "虚构引文"
        with self.assertRaises(ValueError):
            prepare_stage("teach", document, wrong)


class RewriteTests(unittest.TestCase):
    def test_initial_generation_has_only_the_text_output_contract(self):
        tasks = []
        policy = resolve_task_policy()
        result = run_rewrite("结论成立。", policy, lambda task: tasks.append(task) or task["text"],
                             lambda data: rewrite_review(data["original"], data["candidate"], policy))
        self.assertEqual(result["status"], "accepted")
        self.assertEqual(tasks[0]["response_format"], "text")
        self.assertNotIn("revision_instruction", tasks[0])

    def test_host_feedback_keeps_model_inputs_compact_for_a_maximum_size_short_text(self):
        text = "甲。\n" * 10000
        policy = resolve_task_policy()
        captured = {}
        def generate(task):
            captured["generator"] = task
            return text
        def reviewer(data):
            captured["reviewer"] = data
            return rewrite_review(data["original"], data["candidate"], policy)
        result = run_rewrite(text, policy, generate, reviewer)
        self.assertEqual(result["status"], "accepted")
        for request in captured.values():
            self.assertLess(len(json.dumps(request, ensure_ascii=False).encode("utf-8")), 250000)
        summary = captured["reviewer"]["audit"]["statistics"]
        self.assertEqual(summary["text_sha256"], text_hash(text))
        self.assertEqual(summary["diagnostics"]["repeated_prose_line_count"], 9999)
        self.assertLessEqual(len(summary["diagnostics"]["repeated_prose_lines"]), 10)
        self.assertNotIn("sentences", summary["measurement"])
        self.assertEqual(len(statistical_feedback(text)["measurement"]["sentences"]), 10000)

    def test_polish_is_complete_without_research_or_proof_annotations(self):
        task = prepare_rewrite(r"若 $x>0$，结论成立\cite{a}[1]。")
        self.assertEqual(task["task_policy"]["research"], "off")
        self.assertEqual(task["required_steps"], ["rewrite", "audit_rewrite"])
        self.assertEqual(task["conditional_steps"], [])
        self.assertEqual(task["task_policy"]["new_claims"], "forbid")
        self.assertNotIn("controller", task)
        self.assertNotIn("reconstruction", task)
        self.assertLess(len(task["guide"]), 1400)
        self.assertEqual(task["full_guide_tool"], "get_writing_guide")

    def test_research_citations_and_preservation_are_independent(self):
        task = prepare_rewrite("结论成立[1]。", research="required")
        self.assertEqual(task["required_steps"][0], "literature")
        self.assertEqual(task["task_policy"]["citation_policy"], "preserve_existing")
        policy = resolve_task_policy(research="off", citation_policy="add_verified")
        self.assertEqual(policy["source_policy"], "provided_only")
        self.assertIn("source_review", policy["required_checks"])
        for kind in ("explain", "proof_audit"):
            self.assertEqual(prepare_rewrite("材料。", task=kind)["conditional_steps"], ["literature"])
        self.assertEqual(resolve_task_policy(task="research")["citation_policy"], "add_verified")
        self.assertEqual(prepare_rewrite("材料。", explain_changes=True)["task_policy"]["output"], "text_with_changes")

    def test_language_and_reader_are_bound_and_preserve_is_not_a_translation_request(self):
        task = prepare_rewrite("Texte grec αβ.", language="preserve", reader="specialist")
        self.assertEqual(task["language"], "preserve")
        self.assertEqual(task["statistics"]["language"], "en")
        policy = task["task_policy"]
        self.assertNotEqual(task["policy_sha256"], prepare_rewrite(task["text"], language="en", reader="specialist")["policy_sha256"])
        self.assertNotEqual(task["policy_sha256"], prepare_rewrite(task["text"], language="preserve", reader="beginner")["policy_sha256"])
        def generate(data):
            self.assertEqual(data["language"], "preserve")
            self.assertEqual(data["reader"], "specialist")
            return data["text"]
        result = run_rewrite(task["text"], policy, generate,
                             lambda data: rewrite_review(data["original"], data["candidate"], data["task_policy"]))
        self.assertEqual(result["status"], "accepted")

    def test_changed_formula_code_citations_and_literal_locks_block(self):
        pairs = [(r"\begin{align}a&=b\end{align}", r"\begin{align}a&=c\end{align}"),
                 (r"见\cite[定理1]{a}及[2]。", r"见\cite[定理1]{b}及[2]。"),
                 ("~~~\nx=1\n~~~", "~~~\nx=2\n~~~"), ("见[1]。", "见[2]。"),
                 ("“原文。”", "“改文。”")]
        for original, candidate in pairs:
            with self.subTest(original=original):
                result = audit_rewrite(original, candidate, resolve_task_policy())
                self.assertEqual(result["next_action"], "revise")
                self.assertEqual(result["blockers"][0]["id"], "protected_content_changed")
        policy = resolve_task_policy(locks=["所有"])
        self.assertEqual(audit_rewrite("所有对象成立。", "部分对象成立。", policy)["blockers"][0]["id"], "explicit_lock_changed")

    def test_citation_additions_need_permission_and_review_but_never_remove_existing(self):
        policy = resolve_task_policy(citation_policy="add_verified")
        original, candidate = "结论成立[1]。", "结论成立[1][2]。"
        self.assertEqual(audit_rewrite(original, candidate, policy)["next_action"], "needs_review")
        self.assertTrue(audit_rewrite(original, "结论成立[2]。", policy)["blockers"])
        r = rewrite_review(original, candidate, policy)
        with self.assertRaisesRegex(ValueError, "reading"):
            audit_rewrite(original, candidate, policy, r)
        r["checks"][-1]["sources"] = [{"url": "https://example.org/source", "read_scope": "Synthetic fixture", "supports": "Fixture only"}]
        result = audit_rewrite(original, candidate, policy, r)
        self.assertEqual(result["next_action"], "accept")
        self.assertFalse(result["review_provenance"]["execution_verified"])

    def test_explanations_can_add_supported_formulas_without_removing_source_or_adding_citations(self):
        original, candidate = "若 $x>0$。", "若 $x>0$，则 $x^2>0$。"
        self.assertTrue(audit_rewrite(original, candidate, resolve_task_policy())["blockers"])
        policy = resolve_task_policy(task="explain")
        self.assertEqual(audit_rewrite(original, candidate, policy)["next_action"], "needs_review")
        self.assertTrue(audit_rewrite(original, "只有 $x^2>0$。", policy)["blockers"])
        self.assertTrue(audit_rewrite(original, candidate + "[1]", policy)["blockers"])

    def test_style_probe_is_located_but_concrete_contrast_and_source_question_can_be_retained(self):
        probe = "首先，让我们深入探讨这一重要而复杂的问题。需要指出的是，这不仅仅是一个技术细节，而是一个至关重要的理论突破。接下来，我们将逐步揭示其深层本质。"
        result = audit_rewrite("结论成立。", probe, resolve_task_policy())
        self.assertTrue(result["review_findings"])
        self.assertFalse(result["blockers"])
        for text in ("😀我们要证明的不是逐点收敛，而是一致收敛。", "为什么下面的证明需要紧性？"):
            policy = resolve_task_policy()
            r = rewrite_review(text, text, policy)
            checked = audit_rewrite(text, text, policy, r)
            self.assertEqual(checked["next_action"], "accept")
            for f in checked["review_findings"]:
                self.assertEqual(text[f["start"]:f["end"]], f["quote"])
            r["decisions"] = []
            self.assertEqual(audit_rewrite(text, text, policy, r)["next_action"], "needs_review")

    def test_protected_quotes_code_math_and_headings_do_not_trigger_prose_rules(self):
        text = "# 为什么需要条件？\n“你可能会问，为什么？”\n```tex\n让我们深入探讨。\n```\n" + r"\begin{align}\text{不是甲而是乙}\end{align}"
        self.assertEqual(audit_rewrite(text, text, resolve_task_policy())["review_findings"], [])

    def test_clean_measurements_do_not_clear_content_review_or_changed_negation(self):
        original, candidate, policy = "条件不能删除。", "条件可以删除。", resolve_task_policy()
        result = audit_rewrite(original, candidate, policy)
        self.assertEqual(result["next_action"], "needs_review")
        r = rewrite_review(original, candidate, policy, "unresolved")
        self.assertEqual(audit_rewrite(original, candidate, policy, r)["next_action"], "needs_review")
        r["checks"][0]["status"] = "fail"
        self.assertEqual(audit_rewrite(original, candidate, policy, r)["next_action"], "revise")

    def test_original_candidate_policy_and_ruleset_changes_invalidate_review(self):
        original, candidate, policy = "原文。", "终稿。", resolve_task_policy()
        r = rewrite_review(original, candidate, policy)
        for a, b, p, changed in [(original + "改", candidate, policy, r), (original, candidate + "改", policy, r),
                                 (original, candidate, resolve_task_policy(task="explain"), r),
                                 (original, candidate, policy, dict(r, ruleset_version="old"))]:
            with self.assertRaisesRegex(ValueError, "stale"):
                audit_rewrite(a, b, p, changed)
        for change in (lambda x: x["checks"].pop(), lambda x: x["checks"][0].update(quote="伪造"),
                       lambda x: x.update(decisions=[{"finding_id": "old:0:1", "status": "retain", "reason": "old"}])):
            bad = copy.deepcopy(r)
            change(bad)
            with self.assertRaises(ValueError):
                audit_rewrite(original, candidate, policy, bad)

    def test_empty_or_invisible_output_cannot_be_accepted(self):
        for candidate in ("", "\ufeff", "\u001c", "\u200b", "\x00", " \r\n\t\ufeff"):
            result = audit_rewrite("正文。", candidate, resolve_task_policy())
            self.assertEqual(result["next_action"], "revise")
            self.assertIn("empty_candidate", [b["id"] for b in result["blockers"]])
        with self.assertRaises(TypeError):
            prepare_rewrite("正文。", output_format="json")
        with self.assertRaises(ValueError):
            audit_rewrite("原文。", "终稿。", {"task": "polish", "approved": True})

    def test_nested_citations_and_links_need_separate_authorization(self):
        for candidate in ("正文。\n> 参见[2]。", "正文。参见“其他结果[2]”。", "正文。\n> 见 https://example.org/source", "正文。[证明](proof.md)"):
            with self.subTest(candidate=candidate):
                policy = resolve_task_policy(task="explain")
                self.assertTrue(audit_rewrite("正文。", candidate, policy)["blockers"])
                allowed = resolve_task_policy(task="explain", citation_policy="add_verified")
                checked = audit_rewrite("正文。", candidate, allowed)
                self.assertFalse(checked["blockers"])
                self.assertIn("source_review", checked["required_checks"])
        self.assertFalse(audit_rewrite("正文。", "正文。数组可写为 `a[2]`。", resolve_task_policy(task="explain"))["blockers"])
        polish = resolve_task_policy(citation_policy="add_verified")
        self.assertFalse(audit_rewrite("正文。", "正文。[2]", polish)["blockers"])
        for candidate in ("正文。\n> 新结论成立。", "正文。\n> 新结论成立[2]。"):
            self.assertTrue(audit_rewrite("正文。", candidate, polish)["blockers"])

    def test_generation_instructions_follow_effective_policy(self):
        task = prepare_rewrite("正文。", task="polish", research="required", citation_policy="add_verified")
        self.assertIn("本次必须实际检索", task["instruction"])
        self.assertIn("允许补充已核对来源", task["instruction"])
        self.assertNotIn("不新增数学主张、事实或来源", task["instruction"])
        task = prepare_rewrite("正文。", task="research", research="off")
        self.assertIn("本次检索关闭", task["instruction"])
        self.assertNotIn("实际检索并读取", task["instruction"])

    def test_explicit_null_decisions_are_rejected(self):
        policy = resolve_task_policy()
        r = rewrite_review("正文。", "正文。", policy)
        r["decisions"] = None
        with self.assertRaisesRegex(ValueError, "decisions must be a list"):
            audit_rewrite("正文。", "正文。", policy, r)

    def test_host_revises_against_fixed_original_and_delivers_exact_checked_text(self):
        original, policy, seen = "结论成立。", resolve_task_policy(), []
        def generate(task):
            seen.append(task)
            if task["attempt"] == 0:
                return "候选一。"
            self.assertEqual(task["response_format"], "exact_edits")
            self.assertIn("revision_instruction", task)
            self.assertTrue(task["feedback"]["revision_targets"])
            return {"base_sha256": task["base_sha256"], "edits": [
                {"start": 2, "end": 4, "quote": "一。", "replacement": "二。\r\n", "reason": "Fix the reviewed candidate"}]}
        def reviewer(data):
            status = "fail" if data["candidate"] == "候选一。" else "pass"
            return rewrite_review(data["original"], data["candidate"], data["task_policy"], status)
        result = run_rewrite(original, policy, generate, reviewer)
        self.assertEqual(result["text"], "候选二。\r\n")
        self.assertEqual(result["audit"]["candidate_sha256"], text_hash(result["text"]))
        self.assertEqual(result["attempts"], 2)
        self.assertTrue(all(t["text"] == original for t in seen))
        self.assertEqual(seen[1]["previous_candidate"], "候选一。")

    def test_host_budget_errors_and_callback_mutations_cannot_deliver_unchecked_text(self):
        original, policy = "原文。", resolve_task_policy()
        def generate(task):
            task["text"] = "篡改原文"
            task["task_policy"]["new_claims"] = "allow"
            return "候选。"
        def reviewer(data):
            return rewrite_review(data["original"], data["candidate"], data["task_policy"], "unresolved")
        result = run_rewrite(original, policy, generate, reviewer)
        self.assertEqual(result["attempts"], 1)
        self.assertNotIn("text", result)
        self.assertEqual(policy["new_claims"], "forbid")
        def broken(data):
            raise RuntimeError("Review unavailable")
        result = run_rewrite(original, policy, generate, broken)
        self.assertEqual(result["status"], "needs_review")
        self.assertNotIn("text", result)
        self.assertIn("Review unavailable", result["error"])

    def test_exact_edits_preserve_unmodified_unicode_and_reject_stale_or_overlapping_spans(self):
        text = "😀甲。\r\n乙。\r\n保持原样。"
        patch = {"base_sha256": text_hash(text), "edits": [
            {"start": 1, "end": 2, "quote": "甲", "replacement": "甲甲", "reason": "First local fix"},
            {"start": 5, "end": 6, "quote": "乙", "replacement": "丙", "reason": "Second local fix"}]}
        self.assertEqual(apply_text_edits(text, patch), "😀甲甲。\r\n丙。\r\n保持原样。")
        for change in (lambda p: p.update(base_sha256=text_hash(text + "x")),
                       lambda p: p["edits"][0].update(quote="错"),
                       lambda p: p["edits"][1].update(start=1),
                       lambda p: p["edits"].reverse(),
                       lambda p: p.update(edits=[])):
            bad = copy.deepcopy(patch)
            change(bad)
            with self.assertRaises(ValueError):
                apply_text_edits(text, bad)
        self.assertEqual(text, "😀甲。\r\n乙。\r\n保持原样。")

    def test_patch_audit_uses_current_candidate_statistics_and_invalidates_old_review(self):
        original = "😀结论成立。\r\n其他文字。"
        policy = resolve_task_policy()
        patch = {"base_sha256": text_hash(original), "edits": [
            {"start": 1, "end": 3, "quote": "结论", "replacement": "结果", "reason": "Local expression change"}]}
        receipt = audit_rewrite(original, original, policy, edits=patch)
        expected = "😀结果成立。\r\n其他文字。"
        self.assertEqual(receipt["patched_candidate"], expected)
        self.assertEqual(receipt["statistics"], compact_feedback(statistical_feedback(expected)))
        self.assertEqual(receipt["next_action"], "needs_review")
        with self.assertRaisesRegex(ValueError, "stale"):
            audit_rewrite(original, original, policy, rewrite_review(original, original, policy), patch)
        math = "若 $x>0$。"
        patch = {"base_sha256": text_hash(math), "edits": [
            {"start": 4, "end": 5, "quote": ">", "replacement": r"\geq", "reason": "Forbidden condition change"}]}
        self.assertTrue(audit_rewrite(math, math, policy, edits=patch)["blockers"])

    def test_host_rejects_full_regeneration_and_does_not_retry_missing_reviews(self):
        policy = resolve_task_policy()
        result = run_rewrite("原文。", policy, lambda task: "候选。",
                             lambda data: rewrite_review(data["original"], data["candidate"], policy, "fail"))
        self.assertNotIn("text", result)
        self.assertIn("Patch is stale or invalid", result["error"])
        seen = []
        result = run_rewrite("原文。", policy, lambda task: seen.append(task) or "候选。",
                             lambda data: rewrite_review(data["original"], data["candidate"], policy, "unresolved"))
        self.assertEqual(len(seen), 1)
        self.assertEqual(result["status"], "needs_review")

    def test_patch_budget_exhaustion_never_returns_an_unaccepted_text(self):
        policy = resolve_task_policy()
        def generate(task):
            if task["attempt"] == 0:
                return "候选。"
            text = task["previous_candidate"]
            return {"base_sha256": task["base_sha256"], "edits": [
                {"start": 2, "end": 3, "quote": text[2:3], "replacement": "！" if text[2:3] == "。" else "。", "reason": "Synthetic local revision"}]}
        result = run_rewrite("原文。", policy, generate,
                             lambda data: rewrite_review(data["original"], data["candidate"], policy, "fail"))
        self.assertEqual(result["attempts"], 3)
        self.assertNotIn("text", result)

    def test_expression_diagnostics_have_exact_locations_and_explicit_missing_capabilities(self):
        line = "😀条件成立。"
        text = line + "\r\n\r\n" + line + "\r\n> " + line + "\r\n`" + line + "`"
        feedback = statistical_feedback(text)
        repeats = feedback["diagnostics"]["repeated_prose_lines"]
        self.assertEqual(len(repeats), 1)
        self.assertEqual(repeats[0]["start"], len(line) + 4)
        self.assertEqual(text[repeats[0]["start"]:repeats[0]["end"]], line)
        self.assertEqual(text[repeats[0]["first_start"]:repeats[0]["first_end"]], line)
        self.assertEqual(feedback["capabilities"]["linguistic"], "local_parser_not_connected")
        self.assertIsNone(feedback["quality_score"])
        self.assertEqual(len(feedback["measurement"]["features"]), 8)
        different = statistical_feedback("若 $x>0$，结论成立。\n若 $y>0$，结论成立。")
        self.assertFalse(different["diagnostics"]["repeated_prose_lines"])


def review(document, candidate=DRAFT):
    return {"document_id": document["document_id"], "candidate_sha256": text_hash(candidate),
            "reconstruction_sha256": reconstruct(document, annotations(document))["reconstruction_sha256"],
            "checks": [{"id": key, "status": "pass", "start": 0, "end": len(candidate), "quote": candidate,
                        "reason": "Synthetic fixture assessment, not an expert review", "evidence": [anchor(document)]}
                       for key in ("hypotheses", "dependencies", "mechanisms", "attribution", "scope")]}


class ExpositionTests(unittest.TestCase):
    def setUp(self):
        self.doc = parse_document(PAPER)
        self.data = annotations(self.doc)

    def test_null_argument_record_returns_a_missing_finding_without_crashing(self):
        target = self.data["main_theorems"][0]
        self.data["arguments"][target] = None
        result = audit_exposition(self.doc, self.data, DRAFT, DRAFT)
        self.assertFalse(result["editorial_revision_allowed"])
        self.assertEqual(result["mathematics"]["coverage"]["reviewed_arguments"], 0)
        self.assertIn({"id": "missing_argument_record", "node": target}, result["mathematics"]["graph_findings"])

    def test_mathematical_coverage_reports_declarations_separately_from_expression(self):
        result = audit_exposition(self.doc, self.data, DRAFT, DRAFT)
        coverage = result["mathematics"]["coverage"]
        self.assertEqual(coverage["source_codepoints"], len(self.doc["text"]))
        self.assertEqual(coverage["declared_read_codepoints"], len(self.doc["text"]))
        self.assertEqual(coverage["prerequisites"], 4)
        self.assertEqual(coverage["prerequisite_statuses"]["reviewed"], 4)
        self.assertEqual(coverage["reviewed_arguments"], 1)
        self.assertEqual(result["mathematics"]["mathematical_validity"], "not_certified")
        self.data["reading_coverage"] = []
        self.data["coverage"]["n2"]["status"] = "assumed"
        del self.data["coverage"]["n4"]
        result = audit_exposition(self.doc, self.data, DRAFT, DRAFT)
        self.assertEqual(result["mathematics"]["coverage"]["declared_read_codepoints"], 0)
        self.assertEqual(result["mathematics"]["coverage"]["prerequisite_statuses"],
                         {"reviewed": 2, "assumed": 1, "gap": 0, "missing": 1})

    def test_paper_patch_requires_a_fresh_mathematical_review(self):
        patch = {"base_sha256": text_hash(DRAFT), "edits": [
            {"start": 0, "end": 1, "quote": DRAFT[:1], "replacement": "首先", "reason": "Synthetic local edit"}]}
        result = audit_exposition(self.doc, self.data, DRAFT, DRAFT, edits=patch)
        self.assertEqual(result["patched_candidate"], "首先" + DRAFT[1:])
        self.assertFalse(result["editorial_revision_allowed"])
        with self.assertRaisesRegex(ValueError, "draft/source"):
            audit_exposition(self.doc, self.data, DRAFT, DRAFT, review=review(self.doc), edits=patch)

    def test_reader_knowledge_changes_explanation_not_mathematics(self):
        task = prepare_stage("exposition", self.doc, self.data, known_nodes=["n1"])
        self.assertNotIn("n1", task["explanation_order"])
        self.assertIn("n1", task["reconstruction"]["prerequisite_order"])
        with self.assertRaises(ValueError):
            prepare_stage("exposition", self.doc, self.data, known_nodes=["unknown"])

    def test_motivation_receives_gaps_but_exposition_is_gated(self):
        self.data["coverage"]["n4"]["status"] = "gap"
        self.assertTrue(prepare_stage("motivation", self.doc, self.data)["reconstruction"]["findings"])
        with self.assertRaises(ValueError):
            prepare_stage("exposition", self.doc, self.data)

    def test_initial_literature_precedes_graph_and_later_visits_receive_gaps(self):
        initial = prepare_stage("literature", self.doc)
        self.assertEqual(initial["document_id"], self.doc["document_id"])
        self.assertTrue(initial["source_index"])
        self.assertNotIn("reconstruction", initial)
        self.data["coverage"]["n4"]["status"] = "gap"
        later = prepare_stage("literature", self.doc, self.data)
        self.assertTrue(later["reconstruction"]["findings"])
        wrong = dict(self.data, document_id="another-source")
        with self.assertRaises(ValueError):
            prepare_stage("literature", self.doc, wrong)

    def test_measured_statistics_bind_exact_text_and_locations(self):
        result = statistical_feedback(DRAFT, research=ROOT / "research", reference_source="web")
        self.assertEqual(result["measurement"]["text_sha256"], text_hash(DRAFT))
        self.assertEqual(len(result["measurement"]["features"]), 8)
        self.assertTrue(result["comparisons"])
        self.assertTrue(all(c["outside_descriptive_band"] is None for c in result["comparisons"]))
        for span in result["review_locations"]:
            self.assertTrue(DRAFT[span["start"]:span["end"]])

    def test_english_does_not_receive_chinese_thresholds(self):
        result = statistical_feedback("A mathematical explanation.", language="en")
        self.assertEqual(result["status"], "unavailable")
        self.assertEqual(result["comparisons"], [])
        self.assertIn("presentation", result)

    def test_presentation_review_is_separate_from_permission_to_revise(self):
        candidate = DRAFT + '\n$$a=b$$\n$$c=d$$\n$$e=f$$\n$$g=h$$'
        result = audit_exposition(self.doc, self.data, candidate, candidate, review=review(self.doc, candidate))
        self.assertTrue(result["editorial_revision_allowed"])
        self.assertTrue(result["presentation_review_required"])
        self.assertEqual(result["statistics"]["presentation"]["display_math_blocks"], 4)
        task = prepare_stage("editorial", self.doc, self.data, baseline=candidate, candidate=candidate, audit=result)
        self.assertEqual(task["presentation_policy"]["max_display_math_blocks"], 3)
        self.assertTrue(task["measured_feedback"]["presentation"]["over_display_math_limit"])

    def test_no_review_no_polishing_even_if_protection_passes(self):
        result = audit_exposition(self.doc, self.data, DRAFT, DRAFT)
        self.assertFalse(result["editorial_revision_allowed"])
        self.assertFalse(result["content_protection"]["blockers"])
        self.assertEqual(result["statistics"]["status"], "measured")

    def test_current_review_and_measurements_prepare_editorial_task(self):
        result = audit_exposition(self.doc, self.data, DRAFT, DRAFT, review=review(self.doc))
        self.assertTrue(result["editorial_revision_allowed"])
        task = prepare_stage("editorial", self.doc, self.data, baseline=DRAFT, candidate=DRAFT, audit=result)
        self.assertEqual(task["measured_feedback"]["measurement"], result["statistics"]["measurement"])

    def test_selected_reference_is_rechecked_and_preserved(self):
        result = audit_exposition(self.doc, self.data, DRAFT, DRAFT, review=review(self.doc),
                                  research=ROOT / "research", reference_source="web")
        task = prepare_stage("editorial", self.doc, self.data, baseline=DRAFT, candidate=DRAFT,
                             audit=result, research=ROOT / "research")
        self.assertEqual(task["measured_feedback"], result["statistics"])
        result["statistics"]["comparisons"][0]["q10"] = -99
        with self.assertRaises(ValueError):
            prepare_stage("editorial", self.doc, self.data, baseline=DRAFT, candidate=DRAFT,
                          audit=result, research=ROOT / "research")

    def test_stale_or_forged_review_statistics_rejected(self):
        result = audit_exposition(self.doc, self.data, DRAFT, DRAFT, review=review(self.doc))
        for field in ("candidate_sha256", "statistics"):
            changed = copy.deepcopy(result)
            if field == "statistics":
                changed[field]["measurement"]["features"]["F013"]["value"] = 999
            else:
                changed[field] = "old-draft"
            with self.subTest(field=field), self.assertRaises(ValueError):
                prepare_stage("editorial", self.doc, self.data, baseline=DRAFT, candidate=DRAFT, audit=changed)
        with self.assertRaisesRegex(ValueError, "does not belong"):
            audit_exposition(self.doc, self.data, DRAFT, DRAFT + "改稿。", review=review(self.doc))

    def test_changed_proof_role_invalidates_old_mathematical_review(self):
        assessment = review(self.doc)
        self.data["edges"][0]["role"] = "A different interpretation of this dependency"
        with self.assertRaisesRegex(ValueError, "stale"):
            audit_exposition(self.doc, self.data, DRAFT, DRAFT, review=assessment)

    def test_editorial_rechecks_source_and_dependencies_after_a_successful_audit(self):
        receipt = audit_exposition(self.doc, self.data, DRAFT, DRAFT, review=review(self.doc))
        for change in ("source", "evidence", "role"):
            document, data = copy.deepcopy(self.doc), copy.deepcopy(self.data)
            if change == "source":
                document["nodes"][0]["end"] -= 1
            elif change == "evidence":
                data["edges"][0]["evidence"][0]["quote"] = "fabricated"
            else:
                data["edges"][0]["role"] = "A different interpretation"
            with self.subTest(change=change), self.assertRaises(ValueError):
                prepare_stage("editorial", document, data, baseline=DRAFT, candidate=DRAFT, audit=receipt)

    def test_failed_check_and_changed_formula_stop_polishing(self):
        assessment = review(self.doc)
        assessment["checks"][0]["status"] = "fail"
        self.assertFalse(audit_exposition(self.doc, self.data, DRAFT, DRAFT, review=assessment)["editorial_revision_allowed"])
        candidate = DRAFT + "$x=2$"
        result = audit_exposition(self.doc, self.data, DRAFT + "$x=1$", candidate, review=review(self.doc, candidate))
        self.assertTrue(result["content_protection"]["blockers"])
        self.assertFalse(result["editorial_revision_allowed"])

    def test_review_needs_source_evidence_and_all_categories(self):
        assessment = review(self.doc)
        assessment["checks"][0]["evidence"][0]["quote"] = "fabricated"
        with self.assertRaises(ValueError):
            audit_exposition(self.doc, self.data, DRAFT, DRAFT, review=assessment)
        assessment = review(self.doc)
        assessment["checks"].pop()
        with self.assertRaises(ValueError):
            audit_exposition(self.doc, self.data, DRAFT, DRAFT, review=assessment)

    def test_preparation_is_json_serializable_and_stage_specific(self):
        for stage in PROMPTS:
            kwargs = {}
            if stage == "editorial":
                kwargs["audit"] = audit_exposition(self.doc, self.data, DRAFT, DRAFT, review=review(self.doc))
            task = prepare_stage(stage, self.doc, self.data, baseline=DRAFT, candidate=DRAFT, **kwargs)
            json.dumps(task, allow_nan=False)
            self.assertEqual(task["instruction"], PROMPTS[stage])
