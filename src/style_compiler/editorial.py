#!/usr/bin/env python3
"""Offline, non-mutating prose diagnostics. No authorship score or automatic edits."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import unicodedata

from .contracts import Context, Document, Leakage, Provenance, text_hash
from .features import extract
from .profiles import supported_surface_features, verified_research_input

# Conservative protection. Explicit literals cover semantic/format boundaries regex cannot infer.
PROTECTED = re.compile(r'(?ms)^ {0,3}(?P<fence>`{3,}|~{3,})[^\n]*\n.*?^ {0,3}(?P=fence)[^\n]*(?:\n|$)|(?P<ticks>`+)(?!`)(?:(?!(?P=ticks))[^\n])+?(?P=ticks)(?!`)|\$\$.*?\$\$|(?<!\$)\$[^$\n]+\$|\\\[.*?\\\]|\\\(.*?\\\)|^>[^\n]*(?:\n|$)|https?://[^\s<>\]\)]+')
NUMBER = re.compile(r'(?<![\w])(?:\d[\d,]*(?:\.\d+)?)(?:%|％)?|\d+(?:\.\d+)?(?:年|月|日|元|人|次|小时|分钟|公里|米|倍)')
LOGIC = re.compile(r'不超过|不少于|至少|至多|最多|仅限|仅|只有|除非|否则|如果|可能|推测|尚未|不得|不能|并非|不|未|no\b|not\b|only\b|unless\b|may\b', re.I)
SOFT = {
 'generic_opening': r'在(?:当今|这个|如今).{0,16}(?:时代|世界|背景)|In (?:today.s|the rapidly)',
 'automatic_closure': r'总而言之|综上所述|未来可期|Only time will tell|In conclusion',
 'inflated_significance': r'具有里程碑意义|彰显了|赋能|注入.{0,8}活力|game.chang|testament to',
 'performative_chat': r'希望这对你有帮助|问得好|让我们深入|I hope this helps|Great question',
 'balanced_template': r'不仅.{0,50}而且|不只是.{0,50}更是|虽然.{0,50}但是|not only.{0,60}but also',
 'citation_leak': r'contentReference\[|oaicite:|turn\d+(?:search|fetch)\d+|cite_start|\[INSERT [^\]]+\]',
}
DISPLAY_MATH_LIMIT = 3
DISPLAY_ENV = re.compile(r'\\begin\{(equation\*?|align\*?|gather\*?|multline\*?|displaymath)\}.*?\\end\{\1\}', re.S)
PRESENTATION_PATTERNS = {
 'presumed_reader_question': r'你(?:可能|也许|或许)会问|读者(?:可能|也许|往往|自然)?会问|不禁要问|再问(?:自己|一句)?|you (?:may|might) (?:ask|wonder)|one might ask',
 'staged_why_question': r'(?:为什么|为何)[^。！？?\n]{0,100}[？?]|(?<![A-Za-z])why(?![A-Za-z])[^.!?\n]{0,100}\?',
 'forced_reframing': r'不是[^。！？?\n]{0,100}而是|并非[^。！？?\n]{0,100}而是|(?<![A-Za-z])not(?![A-Za-z])[^.!?\n]{0,100}(?<![A-Za-z])but(?![A-Za-z])',
}


def statistical_feedback(text, language="zh", genre="math_exposition", reader="unspecified",
                         research=None, reference_source=None):
    """Measure the current draft and optionally compare verified descriptive references."""
    if language not in {"zh", "en"}:
        raise ValueError("Language must be zh or en")
    if reference_source not in {None, "baike", "web"}:
        raise ValueError("Chinese reference source must be explicitly baike or web")
    identity = text_hash(text)
    result = {"schema": "editorial-feedback/1", "text_sha256": identity,
              "language": language, "genre": genre, "reader": reader, "comparisons": [],
              "reference_source": reference_source,
              "presentation": presentation(text),
              "quality_score": None,
              "limits": "Operational measurements locate review candidates; do not infer semantic paragraphs, missing conditions or prose quality"}
    if language == "en":
        result.update(status="unavailable", reason="Use style-compiler-english with pinned local models and its English contract; Chinese bands are not applicable")
        return result
    document = Document(identity, text, Context(language, genre, "unknown", "editorial_feedback"),
                        Provenance("unknown", identity, "caller-supplied draft", False, False),
                        Leakage(identity, identity, identity, identity))
    measured = extract(document)
    result.update(status="measured", measurement=measured)
    # Preserve exact locations for local review rather than inventing semantic diagnoses.
    lengths = [s["content_chars"] for s in measured["sentences"]]
    extremes = {min(lengths), max(lengths)} if lengths else set()
    result["review_locations"] = [s for s in measured["sentences"]
                                  if s["content_chars"] in extremes]
    result["reference_status"] = "not_selected"
    if research is not None and reference_source is not None:
        research = Path(research)
        manifest = json.loads((research / "manifest.json").read_text(encoding="utf-8"))
        raw = (research / "results.json").read_bytes()
        published = verified_research_input("results.json", raw, manifest)["chinese_surface"]
        for row in supported_surface_features(published):
            key = row["feature_id"]
            m = measured["features"][key]
            low, high = row["train_domains"][reference_source]["human_q10_q90"]
            result["comparisons"].append({"feature_id": key, "value": m["value"], "q10": low, "q90": high,
                "eligible": m["eligible_for_comparison"], "source": reference_source,
                "outside_descriptive_band": (not low <= m["value"] <= high) if m["eligible_for_comparison"] else None,
                "requires": "Read the located sentences in context; a mismatch is not a defect or an instruction to edit"})
        result["reference_status"] = "explicit_source_descriptive_only"
        result["reference_sha256"] = manifest["inputs"]["results.json"]["sha256"]
    return result


def presentation(text):
    """Locate presentation issues without changing mathematics or rating prose."""
    displays = []
    for match in PROTECTED.finditer(text):
        literal = match.group()
        line_start = text.rfind('\n', 0, match.start()) + 1
        line_end = text.find('\n', match.end())
        line_end = len(text) if line_end < 0 else line_end
        standalone_inline = (literal.startswith(('$', r'\('))
            and not text[line_start:match.start()].strip() and not text[match.end():line_end].strip())
        if literal.startswith(('$$', r'\[')) or standalone_inline:
            displays.append({'start': match.start(), 'end': match.end()})
    body = prose(text)
    for match in DISPLAY_ENV.finditer(body):
        displays.append({'start': match.start(), 'end': match.end()})
    body = DISPLAY_ENV.sub(lambda m: ' ' * len(m.group()), body)
    displays.sort(key=lambda span: span['start'])
    findings = []
    if len(displays) > DISPLAY_MATH_LIMIT:
        findings.append({'id': 'display_math_budget_exceeded', 'count': len(displays), 'limit': DISPLAY_MATH_LIMIT})
    for left, right in zip(displays, displays[1:]):
        if not text[left['end']:right['start']].strip():
            findings.append({'id': 'adjacent_display_math', 'start': left['start'], 'end': right['end']})
    for kind, pattern in PRESENTATION_PATTERNS.items():
        for match in re.finditer(pattern, body, re.I):
            findings.append({'id': kind, 'start': match.start(), 'end': match.end(),
                             'span': text[match.start():match.end()]})
    return {'schema': 'presentation-review/1', 'display_math_blocks': len(displays),
            'display_math_limit': DISPLAY_MATH_LIMIT, 'over_display_math_limit': len(displays) > DISPLAY_MATH_LIMIT,
            'display_math_spans': displays, 'review_required': bool(findings), 'findings': findings,
            'limits': 'Layout policy, not a learned quality threshold. Inspect real questions and substantive contrasts in context. Preserve protected mathematics; never delete proof content to satisfy the budget.'}

def sha(raw): return hashlib.sha256(raw).hexdigest()
def protected(text): return [m.group() for m in PROTECTED.finditer(text)]
def prose(text): return PROTECTED.sub(lambda m: ' ' * len(m.group()), text)
def words(text): return re.findall(r'[\u3400-\u9fff]|\b[\w]+\b', text)
def summary(text):
    p = prose(text)
    lengths = [len(words(s)) for s in re.split(r'[。！？!?\n]+|\.(?:\s|$)', p) if words(s)]
    paragraphs = [len(words(s)) for s in re.split(r'\n\s*\n', p) if words(s)]
    return {'sentence_proxy_lengths': lengths, 'paragraph_proxy_lengths': paragraphs,
            'note': 'Surface counts mix Han characters and word tokens; NOT the fixed Chinese parser, no reference threshold or pass band.'}

def lint(original, candidate, locks=()):
    a, b = original.decode('utf-8'), candidate.decode('utf-8')
    blockers, warnings = [], []
    if protected(a) != protected(b): blockers.append({'id':'protected_content_changed', 'reason':'Code, math, block quote or URL changed; inspect exact diff. Intentional edits require task-specific authorization and a fresh baseline.'})
    for literal in locks:
        if not isinstance(literal, str) or not literal: raise ValueError('Every lock must be a nonempty string')
        if a.count(literal) == 0: raise ValueError('Lock absent from original: ' + literal)
        if a.count(literal) != b.count(literal): blockers.append({'id':'explicit_lock_changed', 'literal':literal})
    for label, rx in [('quantity', NUMBER), ('logic_or_uncertainty', LOGIC)]:
        old, new = Counter(rx.findall(prose(a))), Counter(rx.findall(prose(b)))
        if old != new: warnings.append({'id':label+'_changed','removed':dict(old-new),'added':dict(new-old),'requires':'semantic review; lexical differences do not prove changed meaning, equality does not prove preservation'})
    old_math, new_math = Counter(c for c in a if c in '−≤≥≠∀∃∈∉⇒⇔'), Counter(c for c in b if c in '−≤≥≠∀∃∈∉⇒⇔')
    if old_math != new_math: warnings.append({'id':'mathematical_unicode_changed','removed':dict(old_math-new_math),'added':dict(new_math-old_math),'requires':'inspect mathematical meaning; never normalize minus, quantifiers or relations automatically'})
    for match in re.finditer(r'[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f\u200b\u200c\u200d\u202a-\u202e\u2060\u2066-\u2069\ufeff]', b):
        c = match.group(); warnings.append({'id':'unicode_review','offset':match.start(),'codepoint':f'U+{ord(c):04X}','name':unicodedata.name(c,'CONTROL'),'requires':'inspect context; joiners in emoji/scripts, BOM and bidi text may be legitimate; never strip automatically'})
    body = prose(b)
    for kind, pattern in SOFT.items():
        for m in re.finditer(pattern, body, re.I):
            warnings.append({'id':kind,'offset':m.start(),'span':b[m.start():m.end()], 'requires':'contextual judgment; isolated match is not evidence of AI or an instruction to delete'})
    paragraphs = [s.strip() for s in re.split(r'\n\s*\n', body) if s.strip()]
    dupes = [s for s,n in Counter(paragraphs).items() if n > 1]
    if dupes: warnings.append({'id':'repeated_paragraph','spans':dupes,'requires':'check intentional refrain versus redundant restatement'})
    layout = presentation(b)
    warnings.extend(finding | {'requires': 'Review presentation in context; preserve mathematical content and exact source questions'}
                    for finding in layout['findings'])
    return {'schema':'prose-lint/1','original_sha256':sha(original),'candidate_sha256':sha(candidate),
            'status':'BLOCKED_PROTECTED_CHANGE' if blockers else 'REVIEW_REQUIRED' if warnings else 'NO_MECHANICAL_FINDINGS',
            'blockers':blockers,'warnings':warnings,'surface_summary':summary(b),'presentation':layout,
            'semantic_equivalence_proven':False,'quality_or_authorship_score':None,
            'limits':'No script can establish factual preservation, writer identity, reader knowledge, proof validity or prose quality. This tool never rewrites or normalizes text.'}
