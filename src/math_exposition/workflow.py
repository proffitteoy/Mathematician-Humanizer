"""Prepare evidence-bound tasks and keep mathematical and statistical audits separate."""
from math_reader.document import validate_document
from math_reader.graph import reconstruct, validate_evidence
from style_compiler.contracts import text_hash
from style_compiler.editorial import DISPLAY_MATH_LIMIT, lint, statistical_feedback


def audit_exposition(document, annotations, baseline, candidate, language="zh", genre="math_exposition",
                     reader="unspecified", research=None, reference_source=None, review=None):
    graph = reconstruct(document, annotations)
    return _audit_reconstruction(graph, document, annotations, baseline, candidate, language, genre,
                                reader, research, reference_source, review)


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
    gate = accepted and not graph["findings"] and not protected["blockers"]
    feedback = statistical_feedback(candidate, language, genre, reader, research, reference_source)
    return {"schema": "exposition-audit/1", "candidate_sha256": text_hash(candidate),
            "mathematics": mathematics, "content_protection": protected,
            "statistics": feedback,
            "presentation_review_required": feedback["presentation"]["review_required"],
            "editorial_revision_allowed": gate,
            "next_action": "Inspect measurements and revise locally, then repeat both audits" if gate else "Resolve mathematical/source/protection findings before editorial revision",
            "limits": "A recorded model/human assessment is not independent mathematical certification"}


def prepare_stage(stage, document, annotations=None, reader="unspecified", known_nodes=None,
                  baseline=None, candidate=None, audit=None, research=None):
    from .prompts import PROMPTS, CONTROLLER, PROMPT_VERSION
    needs_graph = stage in {"motivation", "exposition", "mathematical_audit", "editorial"} or (stage == "literature" and annotations is not None)
    if not needs_graph or annotations is None:
        validate_document(document)
    if stage not in PROMPTS:
        raise ValueError("Unknown prompt stage: " + stage)
    if needs_graph:
        if annotations is None:
            raise ValueError("This stage requires evidence-bound proof annotations")
        graph = reconstruct(document, annotations)
    result = {"schema": "mathematical-task/1", "prompt_version": PROMPT_VERSION,
              "stage": stage, "controller": CONTROLLER, "instruction": PROMPTS[stage],
              "document_id": document["document_id"], "reader": reader,
              "source_index": [{k: n[k] for k in ("id", "kind", "start", "end", "section")} for n in document["nodes"]],
              "sections": document["sections"],
              "source_warnings": document["warnings"],
              "source_access": "Re-read exact source spans; this index is not evidence of having read the full document"}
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
