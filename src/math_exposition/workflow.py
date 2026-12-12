"""Prepare evidence-bound tasks and keep mathematical and statistical audits separate."""
import copy
from datetime import date
import json
import re

from math_reader.document import validate_document
from math_reader.graph import reconstruct, validate_evidence
from style_compiler.contracts import text_hash
from style_compiler.editorial import (DISPLAY_MATH_LIMIT, RULESET_VERSION, has_content,
                                     apply_text_edits, compact_feedback, lint, protected_spans, statistical_feedback)

ATTEMPT_SCHEMA = {
    "type": ["object", "null"], "required": ["question", "response"], "additionalProperties": False,
    "properties": {key: {"type": "string", "minLength": 1, "maxLength": 30000}
                   for key in ("question", "response", "hint")},
}


def resolve_task_policy(task="polish", research=None, citation_policy=None, locks=None, explain_changes=False,
                        language="zh", reader="unspecified"):
    from .prompts import TASK_DEFAULTS
    if task not in TASK_DEFAULTS:
        raise ValueError("Unknown rewrite task")
    research = TASK_DEFAULTS[task] if research is None else research
    citation_policy = ("add_verified" if task == "research" else "preserve_existing") if citation_policy is None else citation_policy
    if research not in {"off", "on_gap", "required"} or citation_policy not in {"preserve_existing", "add_verified"}:
        raise ValueError("Invalid research or citation policy")
    if type(explain_changes) is not bool:
        raise ValueError("explain_changes must be boolean")
    if language not in {"zh", "en", "preserve"} or not isinstance(reader, str):
        raise ValueError("Invalid output language or reader")
    locks = [] if locks is None else locks
    if not isinstance(locks, list) or any(not isinstance(s, str) or not s for s in locks) or len(set(locks)) != len(locks):
        raise ValueError("Locks must be distinct nonempty strings")
    checks = ["protected_content", "meaning_preservation", "editorial_review"]
    if task == "proof_audit":
        checks.append("argument_review")
    if task == "research" or research == "required" or citation_policy == "add_verified":
        checks.append("source_review")
    return {"schema": "rewrite-policy/1", "task": task, "research": research, "language": language, "reader": reader,
            "source_policy": "provided_only" if research == "off" else "provided_then_verified",
            "citation_policy": citation_policy, "preserve_existing_citations": True,
            "new_claims": "forbid" if task == "polish" else "supported_only",
            "output": "text_with_changes" if explain_changes else "final_text_only",
            "locks": list(locks), "required_checks": checks}


def _rewrite_policy(policy):
    if not isinstance(policy, dict):
        raise ValueError("Use the task_policy returned by prepare_mathematical_rewrite")
    expected = resolve_task_policy(**{k: policy.get(k) for k in ("task", "research", "citation_policy", "locks", "language", "reader")},
                                   explain_changes=policy.get("output") == "text_with_changes")
    if policy != expected:
        raise ValueError("Task policy is incomplete or has unsupported constraints")
    return expected


def _policy_hash(policy):
    return text_hash(json.dumps(policy, ensure_ascii=False, sort_keys=True))


def prepare_rewrite(text, language="zh", reader="unspecified", task="polish", research=None,
                    citation_policy=None, locks=None, explain_changes=False):
    from .prompts import REWRITE_COMMON, REWRITE_INSTRUCTIONS, REWRITE_REVIEW, REWRITE_RESEARCH, REWRITE_CITATIONS
    if not has_content(text) or len(text) > 30000:
        raise ValueError("Rewrite source needs 1–30,000 Unicode code points")
    policy = resolve_task_policy(task, research, citation_policy, locks, explain_changes, language, reader)
    if any(s not in text for s in policy["locks"]):
        raise ValueError("Lock absent from original")
    measurement_language = ("zh" if re.search(r'[\u3400-\u9fff]', text) else "en") if language == "preserve" else language
    instruction = "\n".join((REWRITE_INSTRUCTIONS[task], REWRITE_RESEARCH[policy["research"]],
                              REWRITE_CITATIONS[policy["citation_policy"]], REWRITE_COMMON))
    return {"schema": "rewrite-task/1", "text": text, "original_sha256": text_hash(text),
            "task_policy": policy, "policy_sha256": _policy_hash(policy), "ruleset_version": RULESET_VERSION,
            "language": language, "reader": reader, "guide": instruction, "instruction": instruction,
            "review_instruction": REWRITE_REVIEW, "full_guide_tool": "get_writing_guide",
            "required_steps": (["literature"] if policy["research"] == "required" else []) + ["rewrite", "audit_rewrite"],
            "conditional_steps": ["literature"] if policy["research"] == "on_gap" else [],
            "statistics": compact_feedback(statistical_feedback(text, measurement_language, reader=reader))}


def audit_rewrite(original, candidate, task_policy, review=None, edits=None):
    """Audit a short candidate against the fixed original; no proof graph or model calls."""
    policy = _rewrite_policy(task_policy)
    if not has_content(original) or len(original) > 30000 or not isinstance(candidate, str) or len(candidate) > 30000:
        raise ValueError("Rewrite texts must fit the 30,000-code-point contract")
    if edits is not None:
        candidate = apply_text_edits(candidate, edits)
        if len(candidate) > 30000:
            raise ValueError("Patched rewrite exceeds 30,000 Unicode code points")
    bindings = {"original_sha256": text_hash(original), "candidate_sha256": text_hash(candidate),
                "policy_sha256": _policy_hash(policy), "ruleset_version": RULESET_VERSION}
    blockers = []
    old_spans = protected_spans(original)
    old = [span["literal"] for span in old_spans]
    # Existing protected spans stay in sequence; additions follow this task's authorization.
    index = 0
    for span in protected_spans(candidate):
        literal = span["literal"]
        if index < len(old) and literal == old[index]:
            index += 1
        elif ((not span["content"] or policy["new_claims"] == "supported_only")
              and (not span["reference"] or policy["citation_policy"] == "add_verified")):
            continue
        else:
            blockers.append({"id": "protected_content_changed", "reason": "Protected math, code, quotations, URLs or existing citations changed",
                             "start": span["start"], "end": span["end"], "quote": literal,
                             "expected_original": old[index] if index < len(old) else None})
            break
    if index != len(old) and not blockers:
        blockers.append({"id": "protected_content_changed", "reason": "Protected source content is missing or reordered",
                         "missing_original_spans": old_spans[index:]})
    for literal in policy["locks"]:
        if literal not in original:
            raise ValueError("Lock absent from original")
        if original.count(literal) != candidate.count(literal):
            blockers.append({"id": "explicit_lock_changed", "literal": literal})
    if not has_content(candidate):
        blockers.append({"id": "empty_candidate", "reason": "The final text is empty"})
    language = policy["language"]
    if language == "preserve":
        language = "zh" if re.search(r'[\u3400-\u9fff]', original) else "en"
    feedback = statistical_feedback(candidate, language, reader=policy["reader"])
    findings = copy.deepcopy(feedback["review_findings"])
    required = [c for c in policy["required_checks"] if c != "protected_content"]
    checks, decisions, kind = [], {}, None
    if review is not None:
        if not isinstance(review, dict) or any(review.get(k) != v for k, v in bindings.items()):
            raise ValueError("Rewrite review is stale for this original, candidate, policy or ruleset")
        kind = review.get("kind")
        if kind not in {"model_self_review", "independent_reviewer", "human"}:
            raise ValueError("Declare the caller-reported review kind")
        checks = review.get("checks")
        if not isinstance(checks, list) or any(not isinstance(c, dict) for c in checks) or len(checks) != len(required) or {c.get("id") for c in checks} != set(required):
            raise ValueError("Rewrite review needs all distinct required content checks")
        for check in checks:
            start, end = check.get("start"), check.get("end")
            if (check.get("status") not in {"pass", "fail", "unresolved"}
                or type(start) is not int or type(end) is not int or not 0 <= start < end <= len(candidate)
                or candidate[start:end] != check.get("quote")
                or not has_content(check.get("reason"))):
                raise ValueError("Content checks need exact candidate spans, statuses and reasons")
            if check["id"] == "source_review" and check["status"] == "pass":
                sources = check.get("sources")
                if not isinstance(sources, list) or not sources or any(not isinstance(s, dict) or any(not has_content(s.get(k)) for k in ("url", "read_scope", "supports")) for s in sources):
                    raise ValueError("Source review needs the caller's actual reading and claim-support ledger")
        reported = review.get("decisions", [])
        if not isinstance(reported, list):
            raise ValueError("Finding decisions must be a list")
        finding_ids = {f["id"] for f in findings}
        for decision in reported:
            if (not isinstance(decision, dict) or decision.get("finding_id") not in finding_ids
                or decision["finding_id"] in decisions or decision.get("status") not in {"retain", "revise", "unresolved"}
                or not has_content(decision.get("reason"))):
                raise ValueError("Finding decisions need current IDs, distinct statuses and reasons")
            decisions[decision["finding_id"]] = decision
    for finding in findings:
        decision = decisions.get(finding["id"], {})
        finding.update(status=decision.get("status", "unresolved"), review_reason=decision.get("reason"))
    action = ("revise" if blockers or any(c["status"] == "fail" for c in checks) or any(f["status"] == "revise" for f in findings)
              else "needs_review" if review is None or any(c["status"] == "unresolved" for c in checks) or any(f["status"] == "unresolved" for f in findings)
              else "accept")
    targets = [{"id": f["id"], "start": f["start"], "end": f["end"], "quote": f["quote"],
                "reason": f["review_reason"], "basis": "editorial_review"} for f in findings if f["status"] == "revise"]
    targets.extend({"id": c["id"], "start": c["start"], "end": c["end"], "quote": c["quote"],
                    "reason": c["reason"], "basis": "content_review"} for c in checks if c["status"] == "fail")
    targets.extend({"id": b["id"], "start": b["start"], "end": b["end"], "quote": b["quote"],
                    "reason": b["reason"], "basis": "protected_content"} for b in blockers if "start" in b)
    return {"schema": "rewrite-audit/1", **bindings, "candidate_characters": len(candidate), "blockers": blockers, "review_findings": findings,
            "statistics": compact_feedback(feedback), "revision_targets": targets,
            **({"patched_candidate": candidate} if edits is not None else {}),
            "required_checks": policy["required_checks"], "content_checks": copy.deepcopy(checks),
            "review_provenance": {"mechanical": "programmatic", "content": "caller_reported",
                                  "claimed_kind": kind, "execution_verified": False},
            "review": copy.deepcopy(review), "next_action": action,
            "limits": "Checks bind caller assessments to exact texts and policy; they do not certify semantic equivalence, independent review or writing quality"}


def run_rewrite(original, task_policy, generate, reviewer, max_revisions=2):
    """Controllable hosts call this loop and display only an accepted result's text."""
    if type(max_revisions) is not int or not 0 <= max_revisions <= 10:
        raise ValueError("Revision budget must be an integer from 0 to 10")
    policy = _rewrite_policy(task_policy)
    task = prepare_rewrite(original, **{k: policy[k] for k in ("task", "research", "citation_policy", "locks", "language", "reader")},
                           explain_changes=policy["output"] == "text_with_changes")
    candidate, checked = None, None
    for attempt in range(max_revisions + 1):
        try:
            generated = generate(copy.deepcopy({**task, "previous_candidate": candidate, "feedback": checked, "attempt": attempt,
                "response_format": "text" if attempt == 0 else "exact_edits",
                "base_sha256": None if candidate is None else text_hash(candidate),
                **({"revision_instruction": "Return {base_sha256,edits:[{start,end,quote,replacement,reason}]} in candidate Unicode coordinates; change only diagnosed problems. Never regenerate the full draft."} if attempt else {})}))
            candidate = generated if attempt == 0 else apply_text_edits(candidate, generated)
            checked = audit_rewrite(original, candidate, policy)
            if not checked["blockers"]:
                assessment = reviewer(copy.deepcopy({"original": original, "candidate": candidate, "task_policy": policy, "audit": checked, "instruction": task["review_instruction"]}))
                checked = audit_rewrite(original, candidate, policy, assessment)
        except Exception as exc:
            return {"status": "needs_review", "attempts": attempt + 1, "error": f"{type(exc).__name__}: {exc}", "audit": checked}
        if checked["next_action"] == "accept":
            return {"status": "accepted", "attempts": attempt + 1, "text": candidate, "audit": checked}
        if checked["next_action"] == "needs_review":
            return {"status": "needs_review", "attempts": attempt + 1, "audit": checked}
    return {"status": "needs_review", "attempts": max_revisions + 1, "audit": checked}


def audit_exposition(document, annotations, baseline, candidate, language="zh", genre="math_exposition",
                     reader="unspecified", research=None, reference_source=None, review=None, edits=None):
    if edits is not None:
        candidate = apply_text_edits(candidate, edits)
    graph = reconstruct(document, annotations)
    result = _audit_reconstruction(graph, document, annotations, baseline, candidate, language, genre,
                                  reader, research, reference_source, review)
    if edits is not None:
        result["patched_candidate"] = candidate
    return result


def _audit_reconstruction(graph, document, annotations, baseline, candidate, language, genre,
                         reader, research, reference_source, review):
    """Audit a graph reconstructed inside this call, never a caller-supplied receipt."""
    protected = lint(baseline.encode("utf-8"), candidate.encode("utf-8"))
    # Review receipts bind each assessment to an exact draft and unchanged source.
    accepted = False
    if review is not None:
        if review.get("candidate_sha256") != text_hash(candidate) or review.get("document_id") != document["document_id"]:
            raise ValueError("Mathematical review receipt does not belong to this draft/source")
        if review.get("reconstruction_sha256") != graph["reconstruction_sha256"]:
            raise ValueError("Mathematical review receipt is stale for this proof reconstruction")
        checks = review.get("checks", [])
        required = {"hypotheses", "dependencies", "mechanisms", "attribution", "scope"}
        if {c.get("id") for c in checks} != required or len(checks) != len(required):
            raise ValueError("Mathematical review needs five distinct content checks")
        sources = {d["document_id"]: d for d in [document, *annotations.get("external_sources", [])]}
        for check in checks:
            validate_evidence(check.get("evidence"), sources)
            start, end = check.get("start"), check.get("end")
            if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(candidate):
                raise ValueError("Mathematical review needs exact candidate spans")
            if candidate[start:end] != check.get("quote") or not str(check.get("reason", "")).strip():
                raise ValueError("Mathematical review must quote the checked draft and explain its assessment")
            if check.get("status") not in {"pass", "fail", "unresolved"}:
                raise ValueError("Unknown mathematical review status")
        accepted = all(c["status"] == "pass" for c in checks)
    mathematics = {"status": "review_recorded" if accepted else "review_required",
                   "graph_findings": graph["findings"], "review": review,
                   "mathematical_validity": "not_certified"}
    order = graph["prerequisite_order"]
    statuses = [graph["coverage"].get(n, {}).get("status") for n in order]
    statuses = [s if s in {"reviewed", "assumed", "gap"} else "missing" for s in statuses]
    mathematics["coverage"] = {
        "source_codepoints": len(document["text"]),
        "declared_read_codepoints": len(document["text"]) - sum(r["end"] - r["start"] for r in graph["unread_ranges"]),
        "prerequisites": len(order),
        "prerequisite_statuses": {status: statuses.count(status)
                                  for status in ("reviewed", "assumed", "gap", "missing")},
        "targets": len(graph["targets"]),
        "reviewed_arguments": sum((graph["arguments"].get(n) or {}).get("status") == "reviewed" for n in graph["targets"]),
        "claim_bases": {basis: sum(c["basis"] == basis for c in graph["claims"])
                        for basis in ("explicit_source", "reconstruction", "unverified")},
        "provenance": "caller_annotations_checked_against_source; not comprehension or proof certification"}
    gate = accepted and not graph["findings"] and not protected["blockers"]
    feedback = statistical_feedback(candidate, language, genre, reader, research, reference_source)
    return {"schema": "exposition-audit/1", "candidate_sha256": text_hash(candidate),
            "mathematics": mathematics, "content_protection": protected,
            "statistics": feedback,
            "presentation_review_required": feedback["presentation"]["review_required"],
            "editorial_revision_allowed": gate,
            "next_action": "Inspect measurements and revise locally, then repeat both audits" if gate else "Resolve mathematical/source/protection findings before editorial revision",
            "limits": "A recorded model/human assessment is not independent mathematical certification"}


def prepare_stage(stage="auto", document=None, annotations=None, reader="unspecified", known_nodes=None,
                  baseline=None, candidate=None, audit=None, research=None, request=None,
                  learner_state=None, needs=None, attempt=None):
    from .prompts import (PROMPTS, CONTROLLER, PROMPT_VERSION, NEED_STAGES, KNOWLEDGE_STATES,
                          WORKING_STAGES, PRACTICE_FEEDBACK)
    if not isinstance(stage, str):
        raise ValueError("Stage must be a string")
    if request is not None and (not isinstance(request, str) or not has_content(request) or len(request) > 30000):
        raise ValueError("Request needs 1–30,000 Unicode code points")
    learner_state = [] if learner_state is None else learner_state
    needs = [] if needs is None else needs
    if not isinstance(learner_state, list) or not isinstance(needs, list):
        raise ValueError("learner_state and needs must be lists")
    for item in learner_state:
        if (not isinstance(item, dict) or set(item) != {"concept", "status", "evidence", "observed_at"}
                or item["status"] not in KNOWLEDGE_STATES
                or any(not isinstance(item[k], str) or not has_content(item[k]) for k in ("concept", "evidence", "observed_at"))):
            raise ValueError("Each learner record needs concept, status, evidence and observed_at")
        try:
            observed = date.fromisoformat(item["observed_at"])
        except ValueError:
            raise ValueError("observed_at must be a YYYY-MM-DD date") from None
        if observed.isoformat() != item["observed_at"]:
            raise ValueError("observed_at must be a YYYY-MM-DD date")
    for need in needs:
        if (not isinstance(need, dict) or set(need) != {"kind", "reason"} or not isinstance(need["kind"], str) or need["kind"] not in NEED_STAGES
                or not isinstance(need["reason"], str) or not has_content(need["reason"])):
            raise ValueError("Each need requires a supported kind and a concrete reason")
    requested_stage = stage
    basis = "explicit_stage"
    if stage == "auto":
        if needs:
            stage, basis = NEED_STAGES[needs[0]["kind"]], "first_declared_need"
        elif attempt is not None:
            stage, basis = "practice", "learner_attempt"
        else:
            stage, basis = "plan", "initial_plan"
    if stage not in PROMPTS:
        raise ValueError("Unknown prompt stage: " + stage)
    if attempt is not None:
        if stage != "practice":
            raise ValueError("Submit attempt only for practice or auto without other leading needs")
        fields = ATTEMPT_SCHEMA["properties"]
        if (not isinstance(attempt, dict) or not set(ATTEMPT_SCHEMA["required"]) <= attempt.keys() <= fields.keys()
                or any(not has_content(v) or len(v) > fields[k]["maxLength"] for k, v in attempt.items())):
            raise ValueError("Attempt needs question, response and optional hint, each 1–30,000 Unicode code points")
    needs_graph = stage in {"motivation", "exposition", "mathematical_audit", "editorial"} or (annotations is not None and stage in (*WORKING_STAGES, "literature"))
    if document is None:
        if annotations is not None or known_nodes:
            raise ValueError("Proof annotations and known_nodes require an original document")
        if stage not in WORKING_STAGES and stage != "literature":
            raise ValueError("This stage requires an original document")
        if request is None:
            raise ValueError("Provide request when no original document is supplied")
    elif not needs_graph:
        validate_document(document)
    if needs_graph:
        if annotations is None:
            raise ValueError("This stage requires evidence-bound proof annotations")
        graph = reconstruct(document, annotations)
    result = {"schema": "mathematical-task/1", "prompt_version": PROMPT_VERSION,
              "stage": stage, "controller": CONTROLLER, "instruction": PROMPTS[stage],
              "document_id": document["document_id"] if document else None, "reader": reader,
              "source_index": [{k: n[k] for k in ("id", "kind", "start", "end", "section")} for n in document["nodes"]] if document else [],
              "sections": document["sections"] if document else [],
              "source_warnings": document["warnings"] if document else [],
              "source_access": "Re-read exact source spans; this index is not evidence of having read the full document" if document else "No original document supplied; do not invent paper claims or source anchors",
              "request": request, "learner_state": copy.deepcopy(learner_state),
              "routing": {"requested_stage": requested_stage, "selected_stage": stage,
                          "basis": basis,
                          "needs": copy.deepcopy(needs), "provenance": "caller_reported; not a semantic classifier or evidence of completed work"}}
    if stage in WORKING_STAGES or (stage == "literature" and document is None):
        result["output_scope"] = "working_mathematics; retain open issues; not final manuscript acceptance"
    if attempt is not None:
        result.update(attempt=copy.deepcopy(attempt), instruction=PRACTICE_FEEDBACK)
    if stage == "rewrite":
        result["handoff"] = {"tool": "prepare_mathematical_rewrite", "default_task": "polish"}
    if stage in {"exposition", "editorial"}:
        result["presentation_policy"] = {"max_display_math_blocks": DISPLAY_MATH_LIMIT,
            "prefer_inline_math": True, "invented_reader_questions": False,
            "default_prose": "Direct mathematical statements and causal connections; no staged question-answer sequence or habitual not-X-but-Y turns"}
    if stage in {"structure", "proof"} and annotations is not None:
        if annotations.get("document_id") != document["document_id"]:
            raise ValueError("Starting annotations belong to another document")
        result["starting_annotations"] = annotations
    # Initial literature work precedes the proof graph; later visits can inspect its gaps.
    if needs_graph:
        known = set(known_nodes or [])
        if known - {n["id"] for n in graph["nodes"]}:
            raise ValueError("Reader knowledge refers to unknown nodes")
        if stage in {"exposition", "editorial"} and graph["findings"]:
            raise ValueError("Resolve proof/attribution findings before writing or polishing")
        result.update(reconstruction=graph,
                      explanation_order=[n for n in graph["prerequisite_order"] if n not in known],
                      known_nodes=sorted(known))
    if stage in {"mathematical_audit", "editorial"}:
        if candidate is None or baseline is None:
            raise ValueError("Audit and editorial tasks require the draft and its protected baseline")
        result.update(candidate=candidate, baseline=baseline)
    if stage == "editorial":
        if not isinstance(audit, dict) or audit.get("candidate_sha256") != text_hash(candidate):
            raise ValueError("Editorial task requires a current audit receipt")
        # Recompute gates rather than trusting a caller-supplied success boolean.
        supplied = audit.get("statistics", {})
        language, genre = supplied.get("language", "zh"), supplied.get("genre", "math_exposition")
        feedback_reader, refsource = supplied.get("reader", reader), supplied.get("reference_source")
        if refsource is not None and research is None:
            raise ValueError("Rechecking a selected reference requires the frozen research directory")
        checked = _audit_reconstruction(graph, document, annotations, baseline, candidate, language, genre,
                                       feedback_reader, research, refsource,
                                       review=audit.get("mathematics", {}).get("review"))
        if not checked["editorial_revision_allowed"]:
            raise ValueError("Mathematical audit has not cleared editorial revision")
        measured = checked["statistics"]
        if supplied != measured:
            raise ValueError("Statistics do not match the current draft")
        result["audit"] = checked
        result["measured_feedback"] = measured
    return result
