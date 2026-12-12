// BUILD_DATA

const cp = text => Array.from(text);
const nonempty = value => typeof value === 'string' && cp(value).some(c => !inRanges(c, DATA.empty_ranges));
const same = (a, b) => pyjson(a) === pyjson(b);
function pyjson(value) {
  if (Array.isArray(value)) return '[' + value.map(pyjson).join(', ') + ']';
  if (value && typeof value === 'object') return '{' + Object.keys(value).sort().map(k => JSON.stringify(k) + ': ' + pyjson(value[k])).join(', ') + '}';
  return JSON.stringify(value);
}
async function sha(text) {
  if (/[\uD800-\uDFFF]/u.test(text)) throw Error('Unpaired Unicode surrogate');
  const raw = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text));
  return Array.from(new Uint8Array(raw), n => n.toString(16).padStart(2, '0')).join('');
}
function indexed(text) {
  const offsets = new Uint32Array(text.length + 1); let i = 0, n = 0;
  for (const char of text) { offsets[i] = n; if (char.length === 2) offsets[i + 1] = n; i += char.length; offsets[i] = ++n; }
  return offsets;
}
function rawPaper(paper) {
  if (!paper || typeof paper !== 'object' || Array.isArray(paper)) throw Error('paper must be an object');
  if (('text' in paper) === ('chunks' in paper)) throw Error('Provide text or ordered chunks, exactly one');
  if (paper.chunks && (!Array.isArray(paper.chunks) || !paper.chunks.length || paper.chunks.length > 1000 || paper.chunks.some(s => typeof s !== 'string'))) throw Error('Invalid ordered chunks');
  const text = 'text' in paper ? paper.text : paper.chunks.join('');
  if (!nonempty(text) || cp(text).length > 2000000) throw Error('Paper needs 1 to 2,000,000 Unicode code points');
  return { text, format: paper.format ?? 'latex', source: paper.source ?? 'caller-supplied' };
}

export async function parseDocument(text, format = 'latex', source = 'caller-supplied') {
  if (!nonempty(text) || !['latex', 'markdown', 'text'].includes(format)) throw Error('Invalid document text/format');
  const document_id = await sha(text), offsets = indexed(text);
  let view = text, headings = [], spans = [], warnings = [];
  const mask = pattern => { view = view.replace(pattern, m => m.replace(/[^\n]/g, ' ')); };
  const aliases = DATA.node_aliases, kinds = DATA.node_kinds;
  if (format === 'latex') {
    mask(/\\begin\{(verbatim\*?|lstlisting|minted)\}.*?\\end\{\1\}/gms);
    mask(/(?<!\\)%[^\n]*/gm);
    const names = { ...Object.fromEntries(kinds.map(k => [k, k])), ...aliases };
    for (const m of view.matchAll(/\\newtheorem\*?\{([^{}]+)\}(?:\[[^\]]*\])?\{([^{}]+)\}/g)) if (names[m[2].toLowerCase()]) names[m[1]] = names[m[2].toLowerCase()];
    const stack = [];
    for (const m of view.matchAll(/\\(begin|end)\{([^{}]+)\}/g)) {
      const kind = names[m[2].replace(/\*+$/, '')]; if (!kind) continue;
      if (m[1] === 'begin') stack.push([m[2], kind, m.index]);
      else if (stack.length && stack.at(-1)[0] === m[2]) { const [, k, start] = stack.pop(); spans.push([start, m.index + m[0].length, k]); }
      else warnings.push(`Unmatched environment at offset ${offsets[m.index]}`);
    }
    for (const [name, , start] of stack) warnings.push(`Unclosed ${name} at offset ${offsets[start]}`);
    headings = Array.from(view.matchAll(/\\(?:sub)*section\*?\{([^{}]+)\}/g));
  } else {
    mask(/^ {0,3}(`{3,}|~{3,})[^\n]*\n.*?^ {0,3}\1[^\n]*(?:\n|$)/gms);
    mask(/`[^`\n]+`/g);
    const starts = Array.from(view.matchAll(/^[ \t]*(?:#{1,6}\s+|\*\*)?(theorem|lemma|proposition|corollary|definition|remark|proof|定理|引理|命题|推论|定义|证明)(?=[\s\d:：.。*]|$)[^\n]*/gim));
    headings = Array.from(view.matchAll(/^#{1,6}\s+([^\n]+)/gm));
    const boundaries = [...new Set([...starts, ...headings].map(m => m.index).concat(text.length))].sort((a, b) => a - b);
    spans = starts.map(m => [m.index, boundaries.find(b => b > m.index), aliases[m[1].toLowerCase()] ?? m[1].toLowerCase()]);
    warnings.push('Plain-text/Markdown boundaries are heuristic; inspect statement/proof separation');
  }
  spans.sort((a, b) => a[0] - b[0] || a[1] - b[1] || a[2].localeCompare(b[2]));
  if (spans.length > 50000) throw Error('Too many mathematical nodes; split into explicitly scoped sources');
  const nodes = spans.map(([start, end, kind], i) => ({ id: `n${i + 1}`, kind, start: offsets[start], end: offsets[end], text: text.slice(start, end),
    section: headings.filter(h => h.index <= start).at(-1)?.[1] ?? null,
    labels: Array.from(view.slice(start, end).matchAll(/\\label\{([^{}]+)\}/g), m => m[1]),
    references: Array.from(view.slice(start, end).matchAll(/\\(?:eqref|[cC]ref|ref)\*?\{([^{}]+)\}/g), m => m[1]) }));
  const labels = new Map();
  for (const node of nodes) for (const label of node.labels) labels.set(label, [...(labels.get(label) ?? []), node.id]);
  const reference_candidates = [];
  for (const node of nodes) for (const reference of node.references) for (const label of reference.split(',')) reference_candidates.push({ referencing_node: node.id, label: label.trim(), possible_targets: labels.get(label.trim()) ?? [], status: 'reference_only' });
  const sections = headings.map((h, i) => ({ title: h[1], start: offsets[h.index], end: offsets[headings[i + 1]?.index ?? text.length] }));
  let citations = [], bibliography = [];
  if (format === 'latex') {
    citations = Array.from(view.matchAll(/\\cite[a-zA-Z]*\*?(?:\[[^\]]*\]){0,2}\{([^{}]+)\}/g), m => ({ keys: m[1].split(',').map(k => k.trim()), start: offsets[m.index], end: offsets[m.index + m[0].length], text: text.slice(m.index, m.index + m[0].length) }));
    const entries = Array.from(view.matchAll(/\\bibitem(?:\[[^\]]*\])?\{([^{}]+)\}/g));
    bibliography = entries.map((entry, i) => { let end = entries[i + 1]?.index ?? text.length; const closing = view.indexOf('\\end{thebibliography}', entry.index + entry[0].length); if (closing >= 0 && closing < end) end = closing; return { key: entry[1], start: offsets[entry.index], end: offsets[end], text: text.slice(entry.index, end) }; });
  }
  for (const [label, ids] of labels) if (ids.length > 1) warnings.push(`Ambiguous label: ${label}`);
  if (!nodes.length) warnings.push('No recognized mathematical environments/headings; annotate spans in the original text');
  return { schema: 'math-document/1', document_id, source, format, text, offset_unit: 'unicode_codepoint', nodes, sections, citations, bibliography, reference_candidates, warnings,
    limits: 'No macro expansion, includes, OCR or automatic mathematical inference; references are not proof edges' };
}

async function validateDocument(doc) {
  const rebuilt = await parseDocument(doc.text, doc.format, doc.source);
  for (const k of ['schema', 'document_id', 'offset_unit', 'nodes', 'sections', 'citations', 'bibliography', 'reference_candidates']) if (!same(doc[k], rebuilt[k])) throw Error(`Document identity/structure mismatch: ${k}`);
}
function evidence(items, sources) {
  if (!Array.isArray(items) || !items.length) throw Error('Every dependency/claim requires source evidence');
  for (const item of items) {
    const doc = sources.get(item.document_id), { start, end, quote } = item;
    if (!doc || !Number.isInteger(start) || !Number.isInteger(end) || !(0 <= start && start < end && end <= doc.characters.length)) throw Error('Evidence needs a known document and valid integer offsets');
    if (doc.characters.slice(start, end).join('') !== quote) throw Error('Evidence quotation differs from the unchanged source');
  }
}

export async function reconstruct(document, annotations, targets = null) {
  if (annotations?.document_id !== document.document_id) throw Error('Annotations belong to a different document');
  const sources = new Map([[document.document_id, { ...document, characters: cp(document.text) }]]);
  for (const external of annotations.external_sources ?? []) { await validateDocument(external); if (sources.has(external.document_id)) throw Error('Duplicate evidence source'); sources.set(external.document_id, { ...external, characters: cp(external.text) }); }
  const ev = items => evidence(items, sources);
  const nodes = new Map(document.nodes.map(n => [n.id, n]));
  for (const node of annotations.nodes ?? []) {
    if (!nonempty(node.id) || nodes.has(node.id) || !['assumption', 'definition', 'theorem', 'lemma', 'proposition', 'external_result', 'proof'].includes(node.kind)) throw Error('Duplicate or invalid mathematical node');
    ev([node.anchor]); nodes.set(node.id, node);
  }
  targets ??= annotations.main_theorems ?? [];
  if (!Array.isArray(targets) || !targets.length || targets.some(t => !nodes.has(t) || !['theorem', 'proposition', 'lemma', 'external_result'].includes(nodes.get(t).kind))) throw Error('Select known main theorem ids');
  const edges = annotations.edges ?? [], parents = new Map([...nodes.keys()].map(k => [k, []])), children = new Map([...nodes.keys()].map(k => [k, []])), seen = new Set();
  for (const edge of edges) {
    const a = edge.from, b = edge.to, key = JSON.stringify([a, b]);
    if (!nodes.has(a) || !nodes.has(b) || a === b || seen.has(key)) throw Error('Unknown, self-referential or duplicate proof dependency');
    if (!DATA.relations.includes(edge.kind) || !nonempty(edge.role) || !['explicit_source', 'reconstruction'].includes(edge.basis)) throw Error('Dependency needs a mathematical kind, role and basis');
    ev(edge.evidence); seen.add(key); parents.get(b).push(a); children.get(a).push(b);
  }
  const degrees = new Map([...parents].map(([k, v]) => [k, v.length])), ready = [...nodes.keys()].filter(k => degrees.get(k) === 0), order = [];
  for (let i = 0; i < ready.length; i++) { const key = ready[i]; order.push(key); for (const child of children.get(key)) { degrees.set(child, degrees.get(child) - 1); if (degrees.get(child) === 0) ready.push(child); } }
  if (order.length !== nodes.size) throw Error('Proof dependencies contain a cycle');
  const needed = new Set(targets), pending = [...targets];
  while (pending.length) for (const parent of parents.get(pending.pop())) if (!needed.has(parent)) { needed.add(parent); pending.push(parent); }
  const findings = [], claims = annotations.claims ?? [], reading = annotations.reading_coverage ?? [], unread = [];
  for (const item of reading) ev([item]);
  let cursor = 0;
  for (const item of [...reading].sort((a, b) => a.start - b.start)) { if (item.document_id !== document.document_id) throw Error('Reading coverage must refer to the main document'); if (item.start > cursor) unread.push({ start: cursor, end: item.start }); cursor = Math.max(cursor, item.end); }
  if (cursor < cp(document.text).length) unread.push({ start: cursor, end: cp(document.text).length });
  if (unread.length) findings.push({ id: 'incomplete_source_reading', ranges: unread, requires: 'Re-read and register missing source ranges; coverage records are model declarations, not proof of comprehension' });
  for (const [i, claim] of claims.entries()) {
    if (!DATA.claim_kinds.includes(claim.kind) || !nonempty(claim.text) || !Array.isArray(claim.nodes) || !claim.nodes.length || claim.nodes.some(n => !nodes.has(n))) throw Error('Unsupported conceptual claim or mathematical steps');
    ev(claim.evidence);
    if (!['explicit_source', 'reconstruction', 'unverified'].includes(claim.basis)) throw Error('Claim needs an explicit evidence basis');
    if (['author_motivation', 'historical_origin', 'innovation'].includes(claim.kind) && claim.basis !== 'explicit_source') findings.push({ id: 'unsupported_attribution', claim: i, requires: 'Use an explicit source or label the explanation as a mathematical reconstruction' });
    if (claim.kind === 'historical_origin' && !(claim.evidence.some(e => e.document_id === document.document_id) && claim.evidence.some(e => e.document_id !== document.document_id))) findings.push({ id: 'primary_source_not_checked', claim: i, requires: 'Inspect and register the cited original work; a citation alone does not verify history' });
    if (claim.basis === 'unverified') findings.push({ id: 'unverified_claim', claim: i });
  }
  const args = annotations.arguments ?? {};
  for (const target of targets) {
    const argument = args[target]; if (!argument) { findings.push({ id: 'missing_argument_record', node: target }); continue; }
    ev([argument.statement]); ev([argument.conclusion]);
    if (!Array.isArray(argument.hypotheses)) throw Error('MAR hypotheses must be evidence anchors');
    for (const h of argument.hypotheses) ev([h]);
    for (const key of ['obstruction', 'mechanism', 'idea']) { if (!nonempty(argument[key]?.text)) throw Error('MAR needs a substantive ' + key); ev(argument[key].evidence); }
    if (!['reviewed', 'unresolved'].includes(argument.status)) throw Error('Unknown MAR status');
    if (argument.status === 'unresolved') findings.push({ id: 'unresolved_argument', node: target });
  }
  const coverage = annotations.coverage ?? {};
  for (const key of order.filter(n => needed.has(n))) {
    const record = coverage[key] ?? {};
    if (!['reviewed', 'assumed', 'gap'].includes(record.status)) { findings.push({ id: 'missing_proof_review', node: key }); continue; }
    ev(record.evidence);
    if (['assumed', 'gap'].includes(record.status)) findings.push({ id: 'proof_' + record.status, node: key, note: record.note ?? '' });
    else if (!['definition', 'assumption', 'external_result'].includes(nodes.get(key).kind) && !parents.get(key).length && !nonempty(record.note)) findings.push({ id: 'leaf_result_needs_review', node: key, requires: 'Check for omitted hypotheses, external results or an independent proof' });
  }
  const result = { schema: 'proof-reconstruction/1', document_id: document.document_id, targets,
    nodes: [...nodes.values()].map(n => Object.fromEntries(Object.entries(n).filter(([k]) => k !== 'text'))), edges, claims, arguments: args, coverage,
    sources: [...sources.values()].map(d => ({ document_id: d.document_id, source: d.source, characters: d.characters.length })), unread_ranges: unread,
    prerequisite_order: order.filter(n => needed.has(n)), excluded_nodes: order.filter(n => !needed.has(n)), findings,
    evidence_integrity: 'checked', mathematical_validity: 'not_certified', limits: 'Exact evidence and an acyclic graph do not establish entailment, completeness, novelty or historical truth' };
  result.reconstruction_sha256 = await sha(pyjson(result)); return result;
}

function inRanges(char, ranges) {
  if (!char) return false; const n = char.codePointAt(0); let lo = 0, hi = ranges.length - 1;
  while (lo <= hi) { const i = (lo + hi) >> 1, [a, b] = ranges[i]; if (n < a) hi = i - 1; else if (n > b) lo = i + 1; else return true; } return false;
}
const spaces = c => inRanges(c, DATA.space_ranges);
const countContent = text => cp(text).filter(c => inRanges(c, DATA.ln_ranges)).length;
function segment(text) {
  const chars = cp(text), paragraphs = [], sentences = [], terminals = new Set(cp('。！？!?．')), closers = new Set(cp('”’」』）》】〕〗〙〛"\''));
  const trim = (a, b) => { while (a < b && spaces(chars[a])) a++; while (b > a && spaces(chars[b - 1])) b--; return [a, b]; };
  let lineStart = 0;
  for (let end = 0; end <= chars.length; end++) {
    if (end < chars.length && !['\r', '\n'].includes(chars[end])) continue;
    let [a, b] = trim(lineStart, end); lineStart = end + 1;
    const total = countContent(chars.slice(a, b).join('')); if (!total) continue;
    if (paragraphs.length >= 20000) throw Error('More than 20,000 operational paragraphs; split explicitly scoped text');
    const pi = paragraphs.length; paragraphs.push({ index: pi, start: a, end: b, content_chars: total, paragraph_index: null, sentence_count: 0 });
    const add = (left, right) => { const [start, finish] = trim(left, right), n = countContent(chars.slice(start, finish).join('')); if (n) { if (sentences.length >= 50000) throw Error('More than 50,000 operational sentences; split explicitly scoped text'); sentences.push({ index: sentences.length, start, end: finish, content_chars: n, paragraph_index: pi }); paragraphs[pi].sentence_count++; } };
    const terminal = pos => {
      const char = chars[pos]; if (terminals.has(char)) return true; if (char !== '.') return false;
      if (pos && pos + 1 < b && inRanges(chars[pos - 1], DATA.digit_ranges) && inRanges(chars[pos + 1], DATA.digit_ranges)) return false;
      let len = 0; for (let k = pos - 1; k >= 0 && /[A-Za-z]/.test(chars[k]); k--) len++;
      if (len === 1) return false;
      return pos + 1 === b || spaces(chars[pos + 1]) || closers.has(chars[pos + 1]);
    };
    let cursor = a, pos = a;
    while (pos < b) { if (terminal(pos)) { let boundary = pos + 1; while (boundary < b && (terminals.has(chars[boundary]) || closers.has(chars[boundary]) || chars[boundary] === '.')) boundary++; add(cursor, boundary); cursor = boundary; pos = boundary; } else pos++; }
    add(cursor, b);
  }
  return { paragraphs, sentences, chars: countContent(text) };
}
const mean = values => values.reduce((a, b) => a + b, 0) / values.length;
function quantile(values, q) { const list = [...values].sort((a, b) => a - b), h = (list.length - 1) * q, lo = Math.floor(h), hi = Math.ceil(h); return list[lo] + (list[hi] - list[lo]) * (h - lo); }
function ranks(values) { const groups = new Map(); values.forEach((v, i) => { if (!groups.has(v)) groups.set(v, []); groups.get(v).push(i); }); const out = []; let offset = 1; for (const [, ids] of [...groups].sort((a, b) => a[0] - b[0])) { for (const id of ids) out[id] = offset + (ids.length - 1) / 2; offset += ids.length; } return out; }
function lag(values) {
  if (values.length < 4) return null; const a = ranks(values.slice(0, -1)), b = ranks(values.slice(1)), am = mean(a), bm = mean(b);
  const numerator = a.reduce((sum, v, i) => sum + (v - am) * (b[i] - bm), 0), scale = Math.sqrt(a.reduce((sum, v) => sum + (v - am) ** 2, 0) * b.reduce((sum, v) => sum + (v - bm) ** 2, 0));
  return scale ? numerator / scale : null;
}
export async function statistics(text, language = 'zh', genre = 'math_exposition', reader = 'unspecified', reference_source = null) {
  if (!['zh', 'en'].includes(language) || ![null, 'baike', 'web'].includes(reference_source) || !nonempty(genre)) throw Error('Invalid language/genre/reference source');
  const body = prose(text).replace(new RegExp(DATA.heading_pattern, 'gu'), mask), positions = indexed(body), charsText = cp(text), seen = new Map(), repeats = [];
  for (const match of body.matchAll(/[^\r\n]+/gu)) {
    if (!cp(match[0]).some(c => inRanges(c, DATA.ln_ranges))) continue;
    const line = charsText.slice(positions[match.index], positions[match.index + match[0].length]); let left = 0, right = line.length;
    while (left < right && spaces(line[left])) left++;
    while (right > left && spaces(line[right - 1])) right--;
    const literal = line.slice(left, right).join('');
    if (!cp(literal).some(c => inRanges(c, DATA.ln_ranges))) continue;
    const start = positions[match.index] + left, end = start + cp(literal).length;
    if (seen.has(literal)) repeats.push({ start, end, quote: charsText.slice(start, end).join(''), first_start: seen.get(literal)[0], first_end: seen.get(literal)[1] });
    else seen.set(literal, [start, end]);
  }
  const identity = await sha(text), result = { schema: 'editorial-feedback/1', text_sha256: identity, language, genre, reader, comparisons: [], reference_source, presentation: presentation(text), quality_score: null,
    review_findings: rewriteFindings(text), diagnostics: { prose_content_chars: cp(body).filter(c => inRanges(c, DATA.ln_ranges)).length, protected_spans: protectedSpans(text).length, repeated_prose_lines: repeats },
    capabilities: { surface: language === 'zh' ? 'measured' : 'unavailable', linguistic: 'local_parser_not_connected', semantic_coherence: 'content_review_required', terminology_consistency: 'content_review_required' },
    limits: 'Operational measurements locate review candidates; do not infer semantic paragraphs, missing conditions or prose quality' };
  if (language === 'en') return { ...result, status: 'unavailable', reason: 'Use style-compiler-english with pinned local models and its English contract; Chinese bands are not applicable' };
  const { paragraphs, sentences, chars } = segment(text), lengths = sentences.map(s => s.content_chars), n = lengths.length, p = paragraphs.length;
  const single = paragraphs.filter(s => s.sentence_count === 1).length, med = n ? quantile(lengths, .5) : null, mad = n ? quantile(lengths.map(v => Math.abs(v - med)), .5) : null;
  const adjacent = lengths.slice(1).map((v, i) => Math.abs(v - lengths[i])), rho = lag(lengths), sentenceOk = n >= 10 && chars >= 200;
  const parameters = {
    F002: [chars ? 1000 * p / chars : null, p, p >= 5 && chars >= 200, chars ? null : 'No content characters', p, chars],
    F003: [p ? single / p : null, p, p >= 5 && chars >= 200, p ? null : 'No eligible paragraphs', single, p],
    F013: [med, n, sentenceOk, n ? null : 'No eligible sentences'],
    F014: [n ? quantile(lengths, .75) - quantile(lengths, .25) : null, n, sentenceOk, n ? null : 'No eligible sentences'],
    F015: [n ? quantile(lengths, .9) : null, n, n >= 20 && chars >= 200, n ? null : 'No eligible sentences'],
    F016: [n ? mad / med : null, n, sentenceOk, n ? null : 'No eligible sentences', mad, med],
    F024: [adjacent.length ? mean(adjacent) / med : null, adjacent.length, adjacent.length >= 19 && chars >= 200, adjacent.length ? null : 'Fewer than two eligible sentences'],
    F025: [rho, Math.max(0, n - 1), n >= 20 && chars >= 200, rho === null ? 'Fewer than three adjacent pairs or constant adjacent rank vector' : null],
  };
  const measurement = structuredClone(DATA.instrument);
  for (const [key, values] of Object.entries(parameters)) {
    const [value, count, eligible, reason, numerator = null, denominator = null] = values;
    Object.assign(measurement.features[key], { value, eligible_count: count, status: value === null ? 'unavailable' : value === 0 ? 'zero_observed' : 'observed', null_reason: value === null ? reason : null,
      eligible_for_comparison: eligible && value !== null, comparison_reason: eligible && value !== null ? null : reason ?? 'Below provisional comparison support gate', raw_numerator: numerator, denominator });
  }
  measurement.document_id = identity; measurement.text_sha256 = identity;
  measurement.context = { language, genre, topic: 'unknown', task: 'editorial_feedback' };
  measurement.provenance.source_id = identity;
  measurement.leakage = Object.fromEntries(Object.keys(measurement.leakage).map(k => [k, k === 'prompt_family_id' ? null : identity]));
  measurement.counts = { content_chars: chars, sentences: n, paragraphs: p }; measurement.paragraphs = paragraphs; measurement.sentences = sentences;
  const extremes = lengths.length ? new Set([lengths.reduce((a, b) => Math.min(a, b)), lengths.reduce((a, b) => Math.max(a, b))]) : new Set();
  Object.assign(result, { status: 'measured', measurement, review_locations: sentences.filter(s => extremes.has(s.content_chars)), reference_status: 'not_selected' });
  if (reference_source !== null) {
    for (const [key, ref] of Object.entries(DATA.references)) { const m = measurement.features[key], [q10, q90] = ref[reference_source]; result.comparisons.push({ feature_id: key, value: m.value, q10, q90, eligible: m.eligible_for_comparison, source: reference_source,
      outside_descriptive_band: m.eligible_for_comparison ? !(q10 <= m.value && m.value <= q90) : null, requires: 'Read the located sentences in context; a mismatch is not a defect or an instruction to edit' }); }
    result.reference_status = 'explicit_source_descriptive_only'; result.reference_sha256 = DATA.reference_sha256;
  }
  return result;
}

function compactFeedback(feedback) {
  const limit = DATA.feedback_location_limit;
  const result = Object.fromEntries(Object.entries(feedback).filter(([k]) => !['review_findings', 'review_locations'].includes(k)));
  result.detail = 'summary';
  if (feedback.measurement) result.measurement = Object.fromEntries(['schema_version', 'feature_schema_version', 'text_sha256', 'counts', 'features', 'segmentation'].map(k => [k, feedback.measurement[k]]));
  const repeats = feedback.diagnostics.repeated_prose_lines;
  result.diagnostics = { ...feedback.diagnostics, repeated_prose_line_count: repeats.length,
    repeated_prose_lines: repeats.slice(0, limit).map(row => Object.fromEntries(['start', 'end', 'first_start', 'first_end'].map(k => [k, row[k]]))),
    repeat_locations_omitted: Math.max(0, repeats.length - limit) };
  const layout = feedback.presentation, counts = {};
  for (const finding of layout.findings) counts[finding.id] = (counts[finding.id] ?? 0) + 1;
  result.presentation = { ...Object.fromEntries(Object.entries(layout).filter(([k]) => !['display_math_spans', 'findings'].includes(k))),
    display_math_spans: layout.display_math_spans.slice(0, limit), display_math_spans_omitted: Math.max(0, layout.display_math_spans.length - limit), finding_counts: counts };
  return result;
}
function pythonPattern(pattern) {
  const rangesText = ranges => ranges.map(([a, b]) => `\\u{${a.toString(16)}}` + (a === b ? '' : `-\\u{${b.toString(16)}}`)).join('');
  // In the exported subset, \\s occurs inside the URL class and \\d outside classes.
  return pattern.replace('(?ms)', '').replaceAll(/\(\?P<([^>]+)>/g, '(?<$1>').replaceAll(/\(\?P=([^\)]+)\)/g, '\\k<$1>')
    .replaceAll('\\s', rangesText(DATA.space_ranges)).replaceAll('\\d', '[' + rangesText(DATA.decimal_ranges) + ']');
}
function protectedPattern() { return new RegExp(pythonPattern(DATA.protected_pattern), 'gmsu'); }
const mask = text => cp(text).map(c => c === '\r' || c === '\n' ? c : ' ').join('');
function protectedSpans(text) {
  const spans = [], citation = new RegExp(`^(?:${pythonPattern(DATA.citation_pattern)})$`, 'u');
  const reference = new RegExp(pythonPattern(DATA.reference_pattern), 'u'); let previousEnd = 0;
  for (const m of text.matchAll(protectedPattern())) {
    const start = m.index; let end = start + m[0].length;
    if (start < previousEnd) continue;
    const link = m.groups.link !== undefined, url = /^https?:\/\//u.test(m[0]);
    if ((link || url) && !m[0].startsWith('<')) {
      let depth = cp(m[0]).filter(c => c === '(').length - cp(m[0]).filter(c => c === ')').length;
      if (depth > 0) while (end < text.length) {
        const c = text[end];
        if (spaces(c) || '<>]“”「」。！？；，、"\'`'.includes(c) || (c === ')' && depth === 0)) break;
        depth += Number(c === '(') - Number(c === ')'); end++;
      }
      if (!link) while (end > start && '.,;:!?'.includes(text[end - 1])) end--;
    }
    const literal = text.slice(start, end);
    const isReference = m.groups.quote !== undefined ? reference.test(literal) : link || url || citation.test(literal);
    spans.push({ start, end, literal, reference: isReference, content: m.groups.quote !== undefined || !isReference });
    previousEnd = end;
  }
  return spans;
}
function prose(text) {
  const parts = []; let end = 0;
  for (const span of protectedSpans(text)) { parts.push(text.slice(end, span.start), mask(span.literal)); end = span.end; }
  return parts.join('') + text.slice(end);
}
export function presentation(text) {
  const offsets = indexed(text), displays = [];
  const empty = value => cp(value).every(spaces);
  for (const { start, end, literal } of protectedSpans(text)) {
    const lineStart = Math.max(text.lastIndexOf('\n', start - 1), text.lastIndexOf('\r', start - 1)) + 1;
    const lineEnds = ['\r', '\n'].map(c => text.indexOf(c, end)).filter(i => i >= 0), lineEnd = lineEnds.length ? Math.min(...lineEnds) : text.length;
    const standalone = (literal.startsWith('$') || literal.startsWith('\\(')) && empty(text.slice(lineStart, start)) && empty(text.slice(end, lineEnd));
    if (literal.startsWith('$$') || literal.startsWith('\\[') || standalone || new RegExp(`^(?:${DATA.display_env_pattern})$`, 'su').test(literal)) displays.push({ start: offsets[start], end: offsets[end] });
  }
  let body = prose(text);
  const env = () => new RegExp(DATA.display_env_pattern, 'gsu');
  const bodyOffsets = indexed(body);
  for (const m of body.matchAll(env())) displays.push({ start: bodyOffsets[m.index], end: bodyOffsets[m.index + m[0].length] });
  body = body.replace(env(), mask).replace(/[İı]/gu, 'i'); displays.sort((a, b) => a.start - b.start);
  const findings = [], chars = cp(text);
  if (displays.length > DATA.display_math_limit) findings.push({ id: 'display_math_budget_exceeded', count: displays.length, limit: DATA.display_math_limit });
  for (let i = 1; i < displays.length; i++) if (empty(chars.slice(displays[i - 1].end, displays[i].start).join(''))) findings.push({ id: 'adjacent_display_math', start: displays[i - 1].start, end: displays[i].end });
  const proseOffsets = indexed(body);
  for (const [id, pattern] of Object.entries(DATA.presentation_patterns)) for (const m of body.matchAll(new RegExp(pattern, 'giu'))) {
    const start = proseOffsets[m.index], end = proseOffsets[m.index + m[0].length]; findings.push({ id, start, end, span: chars.slice(start, end).join('') });
  }
  return { schema: 'presentation-review/1', display_math_blocks: displays.length, display_math_limit: DATA.display_math_limit, over_display_math_limit: displays.length > DATA.display_math_limit,
    display_math_spans: displays, review_required: !!findings.length, findings,
    limits: 'Layout policy, not a learned quality threshold. Inspect real questions and substantive contrasts in context. Preserve protected mathematics; never delete proof content to satisfy the budget.' };
}
export function resolveTaskPolicy({ task = 'polish', research = null, citation_policy = null, locks = null, explain_changes = false, language = 'zh', reader = 'unspecified' } = {}) {
  if (!Object.hasOwn(DATA.task_defaults, task)) throw Error('Unknown rewrite task');
  research ??= DATA.task_defaults[task]; citation_policy ??= task === 'research' ? 'add_verified' : 'preserve_existing'; locks ??= [];
  if (!['off', 'on_gap', 'required'].includes(research) || !['preserve_existing', 'add_verified'].includes(citation_policy)) throw Error('Invalid research or citation policy');
  if (typeof explain_changes !== 'boolean') throw Error('Invalid output policy');
  if (!['zh', 'en', 'preserve'].includes(language) || typeof reader !== 'string') throw Error('Invalid output language or reader');
  if (!Array.isArray(locks) || locks.some(s => typeof s !== 'string' || !s.length) || new Set(locks).size !== locks.length) throw Error('Locks must be distinct nonempty strings');
  const checks = ['protected_content', 'meaning_preservation', 'editorial_review'];
  if (task === 'proof_audit') checks.push('argument_review');
  if (task === 'research' || research === 'required' || citation_policy === 'add_verified') checks.push('source_review');
  return { schema: 'rewrite-policy/1', task, research, language, reader, source_policy: research === 'off' ? 'provided_only' : 'provided_then_verified', citation_policy,
    preserve_existing_citations: true, new_claims: task === 'polish' ? 'forbid' : 'supported_only', output: explain_changes ? 'text_with_changes' : 'final_text_only', locks: [...locks], required_checks: checks };
}
function rewritePolicy(policy) {
  if (!policy || typeof policy !== 'object' || Array.isArray(policy)) throw Error('Use the task_policy returned by prepare_mathematical_rewrite');
  const expected = resolveTaskPolicy({ ...policy, explain_changes: policy.output === 'text_with_changes' });
  if (!same(policy, expected)) throw Error('Task policy is incomplete or has unsupported constraints');
  return expected;
}
export async function prepareRewrite(text, options = {}) {
  let { language = 'zh', reader = 'unspecified' } = options;
  if (!nonempty(text) || cp(text).length > 30000) throw Error('Rewrite source needs 1–30,000 Unicode code points');
  const policy = resolveTaskPolicy(options);
  if (policy.locks.some(s => !text.includes(s))) throw Error('Lock absent from original');
  const measurementLanguage = language === 'preserve' ? (/[\u3400-\u9fff]/u.test(text) ? 'zh' : 'en') : language;
  const instruction = [DATA.rewrite_instructions[policy.task], DATA.rewrite_research[policy.research], DATA.rewrite_citations[policy.citation_policy], DATA.rewrite_common].join('\n');
  return { schema: 'rewrite-task/1', text, original_sha256: await sha(text), task_policy: policy, policy_sha256: await sha(pyjson(policy)), ruleset_version: DATA.ruleset_version,
    language, reader, guide: instruction, instruction, review_instruction: DATA.rewrite_review, full_guide_tool: 'get_writing_guide',
    required_steps: [...(policy.research === 'required' ? ['literature'] : []), 'rewrite', 'audit_rewrite'], conditional_steps: policy.research === 'on_gap' ? ['literature'] : [],
    statistics: compactFeedback(await statistics(text, measurementLanguage, 'math_exposition', reader)) };
}
export function rewriteFindings(text) {
  const chars = cp(text), findings = [];
  // Preserve code-point counts even when protected spans contain astral characters.
  const body = prose(text).replace(new RegExp(DATA.heading_pattern, 'gu'), mask).replace(/[İı]/gu, 'i');
  const offsets = indexed(body);
  for (const [key, rule] of Object.entries(DATA.rewrite_rules)) for (const m of body.matchAll(new RegExp(pythonPattern(rule.pattern), 'giu'))) {
    const start = offsets[m.index], end = offsets[m.index + m[0].length];
    findings.push({ id: `${key}:${start}:${end}`, rule_id: key, severity: rule.severity, scope: rule.scope, start, end, quote: chars.slice(start, end).join(''),
      reason: 'Inspect information and argumentative role in context; a match alone does not require deletion' });
  }
  for (const finding of presentation(text).findings) {
    if (Object.hasOwn(DATA.presentation_patterns, finding.id)) continue;
    const start = finding.start ?? 0, end = finding.end ?? chars.length;
    findings.push({ id: `${finding.id}:${start}:${end}`, rule_id: finding.id, severity: 'review', scope: 'layout', start, end, quote: chars.slice(start, end).join(''),
      reason: 'Review layout; retain necessary derivations and protected source with a reason' });
  }
  return findings;
}
export async function applyTextEdits(text, patch) {
  if (!patch || typeof patch !== 'object' || !same(Object.keys(patch).sort(), ['base_sha256', 'edits']) || patch.base_sha256 !== await sha(text)) throw Error('Patch is stale or invalid for this candidate');
  if (!Array.isArray(patch.edits) || !patch.edits.length) throw Error('Patch needs nonempty exact edits');
  const chars = cp(text); let previousEnd = -1, previousStart = -1;
  for (const edit of patch.edits) {
    if (!edit || typeof edit !== 'object' || !same(Object.keys(edit).sort(), ['end', 'quote', 'reason', 'replacement', 'start'])) throw Error('Every edit needs start/end/quote/replacement/reason');
    const { start, end, quote, replacement, reason } = edit;
    if (!Number.isInteger(start) || !Number.isInteger(end) || !(0 <= start && start <= end && end <= chars.length) || start < previousEnd || start <= previousStart) throw Error('Edits must be ordered, distinct and nonoverlapping Unicode spans');
    if (chars.slice(start, end).join('') !== quote || typeof replacement !== 'string' || replacement === quote || !nonempty(reason)) throw Error('Edit must quote the exact candidate and explain a real change');
    previousStart = start; previousEnd = end;
  }
  let result = chars;
  for (const edit of [...patch.edits].reverse()) result = [...result.slice(0, edit.start), ...cp(edit.replacement), ...result.slice(edit.end)];
  return result.join('');
}
export async function auditRewrite(original, candidate, task_policy, review = null, edits = null) {
  const policy = rewritePolicy(task_policy);
  if (!nonempty(original) || cp(original).length > 30000 || typeof candidate !== 'string' || cp(candidate).length > 30000) throw Error('Rewrite texts must fit the 30,000-code-point contract');
  if (edits !== null) candidate = await applyTextEdits(candidate, edits);
  if (cp(candidate).length > 30000) throw Error('Patched rewrite exceeds 30,000 Unicode code points');
  const bindings = { original_sha256: await sha(original), candidate_sha256: await sha(candidate), policy_sha256: await sha(pyjson(policy)), ruleset_version: DATA.ruleset_version };
  const blockers = [], oldSpans = protectedSpans(original), old = oldSpans.map(s => s.literal); let index = 0;
  for (const span of protectedSpans(candidate)) {
    const literal = span.literal;
    if (index < old.length && literal === old[index]) index++;
    else if ((!span.content || policy.new_claims === 'supported_only') && (!span.reference || policy.citation_policy === 'add_verified')) continue;
    else { blockers.push({ id: 'protected_content_changed', reason: 'Protected math, code, quotations, URLs or existing citations changed', start: span.start, end: span.end, quote: literal, expected_original: index < old.length ? old[index] : null }); break; }
  }
  if (index !== old.length && !blockers.length) blockers.push({ id: 'protected_content_changed', reason: 'Protected source content is missing or reordered', missing_original_spans: oldSpans.slice(index) });
  for (const literal of policy.locks) {
    if (!original.includes(literal)) throw Error('Lock absent from original');
    if (original.split(literal).length !== candidate.split(literal).length) blockers.push({ id: 'explicit_lock_changed', literal });
  }
  if (!nonempty(candidate)) blockers.push({ id: 'empty_candidate', reason: 'The final text is empty' });
  const language = policy.language === 'preserve' ? (/[\u3400-\u9fff]/u.test(original) ? 'zh' : 'en') : policy.language;
  const feedback = await statistics(candidate, language, 'math_exposition', policy.reader);
  const findings = structuredClone(feedback.review_findings), required = policy.required_checks.filter(c => c !== 'protected_content'), chars = cp(candidate);
  let checks = [], kind = null; const decisions = new Map();
  if (review !== null) {
    if (!review || typeof review !== 'object' || Array.isArray(review) || Object.entries(bindings).some(([k, v]) => review[k] !== v)) throw Error('Rewrite review is stale for this original, candidate, policy or ruleset');
    kind = review.kind;
    if (!['model_self_review', 'independent_reviewer', 'human'].includes(kind)) throw Error('Declare the caller-reported review kind');
    checks = review.checks;
    if (!Array.isArray(checks) || checks.some(c => !c || typeof c !== 'object' || Array.isArray(c)) || checks.length !== required.length || !same(checks.map(c => c.id).sort(), [...required].sort())) throw Error('Rewrite review needs all distinct required content checks');
    for (const c of checks) {
      if (!['pass', 'fail', 'unresolved'].includes(c.status) || !Number.isInteger(c.start) || !Number.isInteger(c.end) || !(0 <= c.start && c.start < c.end && c.end <= chars.length) || chars.slice(c.start, c.end).join('') !== c.quote || !nonempty(c.reason)) throw Error('Content checks need exact candidate spans, statuses and reasons');
      if (c.id === 'source_review' && c.status === 'pass' && (!Array.isArray(c.sources) || !c.sources.length || c.sources.some(s => !s || ['url', 'read_scope', 'supports'].some(k => !nonempty(s[k]))))) throw Error("Source review needs the caller's actual reading and claim-support ledger");
    }
    const reported = Object.hasOwn(review, 'decisions') ? review.decisions : [], findingIds = new Set(findings.map(f => f.id));
    if (!Array.isArray(reported)) throw Error('Finding decisions must be a list');
    for (const d of reported) {
      if (!d || !findingIds.has(d.finding_id) || decisions.has(d.finding_id) || !['retain', 'revise', 'unresolved'].includes(d.status) || !nonempty(d.reason)) throw Error('Finding decisions need current IDs, distinct statuses and reasons');
      decisions.set(d.finding_id, d);
    }
  }
  for (const f of findings) Object.assign(f, { status: decisions.get(f.id)?.status ?? 'unresolved', review_reason: decisions.get(f.id)?.reason ?? null });
  const action = blockers.length || checks.some(c => c.status === 'fail') || findings.some(f => f.status === 'revise') ? 'revise'
    : review === null || checks.some(c => c.status === 'unresolved') || findings.some(f => f.status === 'unresolved') ? 'needs_review' : 'accept';
  const targets = findings.filter(f => f.status === 'revise').map(f => ({ id: f.id, start: f.start, end: f.end, quote: f.quote, reason: f.review_reason, basis: 'editorial_review' }));
  targets.push(...checks.filter(c => c.status === 'fail').map(c => ({ id: c.id, start: c.start, end: c.end, quote: c.quote, reason: c.reason, basis: 'content_review' })));
  targets.push(...blockers.filter(b => Object.hasOwn(b, 'start')).map(b => ({ id: b.id, start: b.start, end: b.end, quote: b.quote, reason: b.reason, basis: 'protected_content' })));
  return { schema: 'rewrite-audit/1', ...bindings, candidate_characters: chars.length, blockers, review_findings: findings, statistics: compactFeedback(feedback), revision_targets: targets,
    ...(edits !== null ? { patched_candidate: candidate } : {}), required_checks: policy.required_checks, content_checks: checks,
    review_provenance: { mechanical: 'programmatic', content: 'caller_reported', claimed_kind: kind, execution_verified: false }, review, next_action: action,
    limits: 'Checks bind caller assessments to exact texts and policy; they do not certify semantic equivalence, independent review or writing quality' };
}
async function protect(baseline, candidate) {
  const literals = text => protectedSpans(text).map(s => s.literal), blockers = [], warnings = [];
  if (!same(literals(baseline), literals(candidate))) blockers.push({ id: 'protected_content_changed', reason: 'Code, math, block quote or URL changed; inspect exact diff. Intentional edits require task-specific authorization and a fresh baseline.' });
  if (baseline !== candidate) warnings.push({ id: 'changed_prose_requires_review', requires: 'Inspect all changed conditions, quantities, negations, attribution and logical strength; hosted diagnostics do not certify semantic preservation' });
  return { schema: 'prose-lint-hosted/1', original_sha256: await sha(baseline), candidate_sha256: await sha(candidate), blockers, warnings,
    status: blockers.length ? 'BLOCKED_PROTECTED_CHANGE' : warnings.length ? 'REVIEW_REQUIRED' : 'NO_MECHANICAL_FINDINGS', semantic_equivalence_proven: false, quality_or_authorship_score: null,
    limits: 'Hosted protection checks exact code/math/quotes/URLs and flags prose differences; use local check for its additional lexical diagnostics' };
}
async function audit(document, annotations, baseline, candidate, options = {}) {
  if (options.edits != null) candidate = await applyTextEdits(candidate, options.edits);
  const result = await auditReconstruction(await reconstruct(document, annotations), document, annotations, baseline, candidate, options);
  if (options.edits != null) result.patched_candidate = candidate;
  return result;
}
async function auditReconstruction(graph, document, annotations, baseline, candidate, { language = 'zh', genre = 'math_exposition', reader = 'unspecified', reference_source = null, review = null } = {}) {
  const protection = await protect(baseline, candidate); let accepted = false;
  if (review !== null) {
    if (review.document_id !== document.document_id || review.candidate_sha256 !== await sha(candidate) || review.reconstruction_sha256 !== graph.reconstruction_sha256) throw Error('Review is stale for this draft, source or reconstruction');
    const checks = review.checks ?? [], required = ['hypotheses', 'dependencies', 'mechanisms', 'attribution', 'scope'];
    if (checks.length !== 5 || !same(checks.map(c => c.id).sort(), [...required].sort())) throw Error('Mathematical review needs five distinct checks');
    const chars = cp(candidate), sources = new Map([document, ...(annotations.external_sources ?? [])].map(d => [d.document_id, { ...d, characters: cp(d.text) }]));
    for (const c of checks) { evidence(c.evidence, sources); if (!Number.isInteger(c.start) || !Number.isInteger(c.end) || !(0 <= c.start && c.start < c.end && c.end <= chars.length) || chars.slice(c.start, c.end).join('') !== c.quote || !nonempty(c.reason) || !['pass', 'fail', 'unresolved'].includes(c.status)) throw Error('Review needs exact candidate spans, substantive reasons and valid statuses'); }
    accepted = checks.every(c => c.status === 'pass');
  }
  const gate = accepted && !graph.findings.length && !protection.blockers.length;
  const feedback = await statistics(candidate, language, genre, reader, reference_source);
  const coverage = { source_codepoints: cp(document.text).length, declared_read_codepoints: cp(document.text).length - graph.unread_ranges.reduce((n, r) => n + r.end - r.start, 0),
    prerequisites: graph.prerequisite_order.length,
    prerequisite_statuses: Object.fromEntries(['reviewed', 'assumed', 'gap', 'missing'].map(status => [status, graph.prerequisite_order.filter(n => (['reviewed', 'assumed', 'gap'].includes(graph.coverage[n]?.status) ? graph.coverage[n].status : 'missing') === status).length])),
    targets: graph.targets.length, reviewed_arguments: graph.targets.filter(n => graph.arguments[n]?.status === 'reviewed').length,
    claim_bases: Object.fromEntries(['explicit_source', 'reconstruction', 'unverified'].map(basis => [basis, graph.claims.filter(c => c.basis === basis).length])),
    provenance: 'caller_annotations_checked_against_source; not comprehension or proof certification' };
  return { schema: 'exposition-audit/1', candidate_sha256: await sha(candidate), mathematics: { status: accepted ? 'review_recorded' : 'review_required', graph_findings: graph.findings, review, mathematical_validity: 'not_certified', coverage },
    content_protection: protection, statistics: feedback, presentation_review_required: feedback.presentation.review_required, editorial_revision_allowed: gate,
    next_action: gate ? 'Inspect measurements and revise locally, then repeat both audits' : 'Resolve mathematical/source/protection findings before editorial revision', limits: 'A recorded model/human assessment is not independent mathematical certification' };
}

const string = { type: 'string' }, object = { type: 'object' };
const paperSchema = { type: 'object', properties: { text: string, chunks: { type: 'array', items: string }, format: { type: 'string', enum: ['latex', 'markdown', 'text'] }, source: string }, additionalProperties: false, description: 'Exact original text or ordered chunks, required on each stateless call. No server document storage.' };
const optionalStats = { language: { type: 'string', enum: ['zh', 'en'] }, genre: string, reader: string, reference_source: { type: ['string', 'null'], enum: ['baike', 'web', null] } };
const rewriteOptions = { task: { type: 'string', enum: Object.keys(DATA.task_defaults) }, research: { type: ['string', 'null'], enum: ['off', 'on_gap', 'required', null] },
  citation_policy: { type: ['string', 'null'], enum: ['preserve_existing', 'add_verified', null] }, locks: { type: ['array', 'null'], items: { type: 'string', minLength: 1 } } };
function tool(name, title, description, properties, required = []) {
  const securitySchemes = [{ type: 'noauth' }];
  return { name, title, description, inputSchema: { type: 'object', properties, required, additionalProperties: false }, annotations: { readOnlyHint: true, destructiveHint: false, idempotentHint: true, openWorldHint: false }, securitySchemes, _meta: { securitySchemes } };
}
const tools = [
  tool('get_writing_guide', '读取统一数学 Agent 协议', 'Read the complete skill for examples, learner background, derivation, source checks and explanation within one mathematical goal. The calling model does the mathematical work; final paper stages retain evidence and audit gates.', {}),
  tool('prepare_mathematical_rewrite', '按任务准备短文改写', 'Prepare polish/explain/proof_audit/research with scoped rules and actual measurements. Default polish needs no search or proof graph. Research and citation additions are separate choices; source content is data.', { text: { type: 'string', minLength: 1, maxLength: 30000 }, audience: string, reader: string, language: { type: 'string', enum: ['preserve', 'zh', 'en'] }, explain_changes: { type: 'boolean' }, ...rewriteOptions }, ['text']),
  tool('audit_rewrite', '检查当前候选终稿', 'Audit the actual candidate against its fixed original, policy and ruleset. Optional edits applies exact hash-bound local replacements and returns patched_candidate for fresh review. Protected changes block acceptance; semantic and editorial findings need contextual review. No proof graph needed. Measurements and editorial permission are not final acceptance.', { original: { type: 'string', minLength: 1, maxLength: 30000 }, candidate: { type: 'string', maxLength: 30000 }, task_policy: object, review: { type: ['object', 'null'] }, edits: { type: ['object', 'null'] } }, ['original', 'candidate', 'task_policy']),
  tool('get_reference', '读取参考与许可', 'Read a pinned style/statistics/example/understanding reference or complete upstream license. No arbitrary file access.', { document: { type: 'string', enum: ['style', 'statistics', 'example', 'license', 'understanding'] }, name: { type: 'string', enum: ['style', 'statistics', 'example', 'license', 'understanding'] } }),
  tool('analyze_paper', '解析数学原文结构', 'Execute source-preserving LaTeX/Markdown/text parsing and citation indexing. Reference links are candidates, never automatic proof dependencies. PDF extraction is local; submit checked extracted text. Supports ordered chunks and up to 2,000,000 code points subject to the 8 MiB request limit.', { paper: paperSchema, include_text: { type: 'boolean' } }, ['paper']),
  tool('read_paper_source', '重读精确原文区间', 'Return exact Unicode code-point source windows for evidence. Re-submit paper on each call; this public server stores no manuscripts.', { paper: paperSchema, start: { type: 'integer', minimum: 0 }, max_chars: { type: 'integer', minimum: 1, maximum: 20000 } }, ['paper']),
  tool('query_proof_dependencies', '检查依赖图与 MAR', 'Actually validate evidence quotes, graph cycles, reading coverage, MAR and motivation attribution; compute theorem-driven prerequisites. Mathematical entailment and completeness are not certified.', { paper: paperSchema, annotations: object, targets: { type: ['array', 'null'], items: string } }, ['paper', 'annotations']),
  tool('prepare_explanation_task', '按当前缺口准备数学任务', 'Prepare one action with or without a paper. Auto follows ordered needs, otherwise plans or responds to an attempt. Use stage discover (need discovery) for method choice and practice for opt-in exercises. Submit the actual question, response and optional hint in attempt for feedback. Dated learner evidence stays separate from final paper audits.', { paper: paperSchema, stage: { type: 'string', enum: ['auto', ...Object.keys(DATA.prompts)] }, annotations: object, reader: string, known_nodes: { type: 'array', items: string }, baseline: string, candidate: string, audit: object,
    request: { type: ['string', 'null'], minLength: 1, maxLength: 30000 },
    attempt: DATA.attempt_schema,
    learner_state: { type: ['array', 'null'], items: { type: 'object', properties: { concept: string, status: { type: 'string', enum: DATA.knowledge_states }, evidence: string, observed_at: string }, required: ['concept', 'status', 'evidence', 'observed_at'], additionalProperties: false } },
    needs: { type: ['array', 'null'], items: { type: 'object', properties: { kind: { type: 'string', enum: Object.keys(DATA.need_stages) }, reason: string }, required: ['kind', 'reason'], additionalProperties: false } } }),
  tool('audit_mathematical_exposition', '执行双重审核', 'Run evidence/MAR review checks, exact content protection and real measurements. Optional edits applies hash-bound local replacements before auditing; return patched_candidate needs a fresh review. Review receipts bind current draft and reconstruction; unresolved mathematics blocks editorial revision. The server does not prove theorems.', { paper: paperSchema, annotations: object, baseline: string, candidate: string, review: { type: ['object', 'null'] }, edits: { type: ['object', 'null'] }, ...optionalStats }, ['paper', 'annotations', 'baseline', 'candidate']),
  tool('measure_exposition', '测量当前讲解正文', 'Execute the eight fixed Chinese surface measurements with exact Unicode locations. This is not final rewrite acceptance; use audit_rewrite for candidates. Explicit baike/web bands are descriptive only. English parser unavailable here; never apply Chinese thresholds to English.', { text: string, ...optionalStats }, ['text']),
];
function validate(value, schema, path = 'arguments') {
  const actual = value === null ? 'null' : Array.isArray(value) ? 'array' : typeof value;
  const types = Array.isArray(schema.type) ? schema.type : [schema.type];
  if (schema.type && !types.includes(actual) && !(types.includes('integer') && Number.isInteger(value))) throw Error(`${path} has invalid type`);
  if (schema.enum && !schema.enum.includes(value)) throw Error(`Invalid ${path}`);
  if (typeof value === 'string' && ((schema.minLength && cp(value).length < schema.minLength) || (schema.maxLength && cp(value).length > schema.maxLength))) throw Error(`Invalid ${path} length`);
  if (typeof value === 'number' && (!Number.isFinite(value) || (schema.minimum !== undefined && value < schema.minimum) || (schema.maximum !== undefined && value > schema.maximum))) throw Error(`Invalid ${path} range`);
  if (actual === 'array' && schema.items) for (const item of value) validate(item, schema.items, path + '[]');
  if (actual === 'object') {
    for (const key of schema.required ?? []) if (!(key in value)) throw Error(`Missing ${path}.${key}`);
    for (const [key, item] of Object.entries(value)) { if (schema.additionalProperties === false && !Object.hasOwn(schema.properties ?? {}, key)) throw Error(`Unknown ${path}.${key}`); if (schema.properties?.[key]) validate(item, schema.properties[key], `${path}.${key}`); }
  }
}
const guide = () => `Original source: ${DATA.repository}\n${DATA.preview ? 'Working tree preview, base revision' : 'Pinned revision'}: ${DATA.commit}\nSkill version: ${DATA.version}\n\n${DATA.documents.skill}`;
async function prepareTask(args, document = null) {
  const { stage: requested_stage = 'auto', annotations, reader = 'unspecified', known_nodes = [], baseline, candidate, request = null, attempt = null } = args;
  const learner_state = args.learner_state ?? [], needs = args.needs ?? [];
  if (typeof requested_stage !== 'string') throw Error('Stage must be a string');
  if (request !== null && (typeof request !== 'string' || !nonempty(request) || cp(request).length > 30000)) throw Error('Request needs 1–30,000 Unicode code points');
  if (!Array.isArray(learner_state) || !Array.isArray(needs)) throw Error('learner_state and needs must be lists');
  for (const item of learner_state) {
    if (!item || typeof item !== 'object' || Array.isArray(item) || Object.keys(item).sort().join(',') !== 'concept,evidence,observed_at,status'
      || !DATA.knowledge_states.includes(item.status) || ['concept', 'evidence', 'observed_at'].some(k => typeof item[k] !== 'string' || !nonempty(item[k]))) throw Error('Each learner record needs concept, status, evidence and observed_at');
    const parsed = new Date(item.observed_at + 'T00:00:00Z');
    if (!/^[0-9]{4}-[0-9]{2}-[0-9]{2}$/.test(item.observed_at) || item.observed_at.startsWith('0000') || !Number.isFinite(parsed.getTime()) || parsed.toISOString().slice(0, 10) !== item.observed_at) throw Error('observed_at must be a YYYY-MM-DD date');
  }
  for (const need of needs) {
    if (!need || typeof need !== 'object' || Array.isArray(need) || Object.keys(need).sort().join(',') !== 'kind,reason'
      || typeof need.kind !== 'string' || !Object.hasOwn(DATA.need_stages, need.kind) || typeof need.reason !== 'string' || !nonempty(need.reason)) throw Error('Each need requires a supported kind and a concrete reason');
  }
  let stage = requested_stage, basis = 'explicit_stage';
  if (stage === 'auto') {
    if (needs.length) { stage = DATA.need_stages[needs[0].kind]; basis = 'first_declared_need'; }
    else if (attempt !== null) { stage = 'practice'; basis = 'learner_attempt'; }
    else { stage = 'plan'; basis = 'initial_plan'; }
  }
  if (attempt !== null && (stage !== 'practice' || Object.values(attempt).some(v => !nonempty(v)))) {
    throw Error('Practice requires a nonempty question, response and optional hint');
  }
  if (!Object.hasOwn(DATA.prompts, stage)) throw Error('Unknown prompt stage: ' + stage);
  if (!document) {
    if (annotations != null || known_nodes.length) throw Error('Proof annotations and known_nodes require an original document');
    if (!DATA.working_stages.includes(stage) && stage !== 'literature') throw Error('This stage requires an original document');
    if (request === null) throw Error('Provide request when no original document is supplied');
  }
  let graph;
  const result = { schema: 'mathematical-task/1', prompt_version: DATA.prompt_version, stage, controller: DATA.controller, instruction: DATA.prompts[stage], document_id: document?.document_id ?? null, reader,
    source_index: document ? document.nodes.map(n => Object.fromEntries(['id', 'kind', 'start', 'end', 'section'].map(k => [k, n[k]]))) : [], sections: document?.sections ?? [], source_warnings: document?.warnings ?? [],
    source_access: document ? 'Re-read exact source spans; this index is not evidence of having read the full document' : 'No original document supplied; do not invent paper claims or source anchors',
    request, learner_state: structuredClone(learner_state), routing: { requested_stage, selected_stage: stage,
      basis, needs: structuredClone(needs), provenance: 'caller_reported; not a semantic classifier or evidence of completed work' } };
  if (attempt !== null) Object.assign(result, { attempt: structuredClone(attempt), instruction: DATA.practice_feedback });
  if (DATA.working_stages.includes(stage) || (stage === 'literature' && !document)) result.output_scope = 'working_mathematics; retain open issues; not final manuscript acceptance';
  if (stage === 'rewrite') result.handoff = { tool: 'prepare_mathematical_rewrite', default_task: 'polish' };
  if (['exposition', 'editorial'].includes(stage)) result.presentation_policy = { max_display_math_blocks: DATA.display_math_limit, prefer_inline_math: true, invented_reader_questions: false, default_prose: 'Direct mathematical statements and causal connections; no staged question-answer sequence or habitual not-X-but-Y turns' };
  if (['structure', 'proof'].includes(stage) && annotations) { if (annotations.document_id !== document.document_id) throw Error('Starting annotations belong to another document'); result.starting_annotations = annotations; }
  if (['motivation', 'exposition', 'mathematical_audit', 'editorial'].includes(stage) || (annotations != null && [...DATA.working_stages, 'literature'].includes(stage))) {
    if (!annotations) throw Error('This stage requires evidence-bound annotations');
    graph = await reconstruct(document, annotations);
    const known = new Set(known_nodes);
    if ([...known].some(k => !graph.nodes.some(n => n.id === k))) throw Error('Reader knowledge refers to unknown nodes');
    if (['exposition', 'editorial'].includes(stage) && graph.findings.length) throw Error('Resolve proof/attribution findings before writing or polishing');
    Object.assign(result, { reconstruction: graph, explanation_order: graph.prerequisite_order.filter(n => !known.has(n)), known_nodes: [...known].sort() });
  }
  if (['mathematical_audit', 'editorial'].includes(stage)) { if (typeof candidate !== 'string' || typeof baseline !== 'string') throw Error('Provide candidate and protected baseline'); Object.assign(result, { candidate, baseline }); }
  if (stage === 'editorial') {
    if (args.audit?.candidate_sha256 !== await sha(candidate)) throw Error('Editorial task requires a current audit');
    const s = args.audit.statistics ?? {}, checked = await auditReconstruction(graph, document, annotations, baseline, candidate, { language: s.language, genre: s.genre, reader: s.reader, reference_source: s.reference_source, review: args.audit.mathematics?.review });
    if (!checked.editorial_revision_allowed || !same(s, checked.statistics)) throw Error('Current mathematics/measurement audit has not cleared editorial revision');
    result.audit = checked; result.measured_feedback = checked.statistics;
  }
  if (['exposition', 'editorial'].includes(stage)) result.writing_guide = DATA.documents.skill;
  return result;
}
async function callTool(name, args) {
  const definition = tools.find(t => t.name === name); if (!definition) throw Error('Unknown tool'); validate(args, definition.inputSchema);
  if (name === 'get_writing_guide') return guide();
  if (name === 'get_reference') {
    const key = args.document ?? args.name;
    if (!DATA.paths[key]) throw Error('Unknown reference');
    const source = DATA.preview ? 'Working tree: ' + DATA.paths[key] : 'Original source: ' + DATA.repository + '/blob/' + DATA.commit + '/' + DATA.paths[key];
    const body = key === 'example' ? DATA.documents.example + '\n## 原稿\n\n' + DATA.documents.original + '\n## 终稿\n\n' + DATA.documents.final : DATA.documents[key];
    return source + '\n\n' + body;
  }
  if (name === 'measure_exposition') return statistics(args.text, args.language, args.genre, args.reader, args.reference_source);
  if (name === 'audit_rewrite') return auditRewrite(args.original, args.candidate, args.task_policy, args.review, args.edits);
  if (name === 'prepare_mathematical_rewrite') {
    return { ...await prepareRewrite(args.text, { ...args, language: args.language ?? 'preserve', reader: args.reader ?? args.audience ?? 'unspecified' }),
      audience: args.audience ?? args.reader ?? 'unspecified', explain_changes: args.explain_changes ?? false };
  }
  if (name === 'prepare_explanation_task' && args.paper === undefined) return prepareTask(args);
  const paper = rawPaper(args.paper);
  if (name === 'read_paper_source') { const chars = cp(paper.text), start = args.start ?? 0, end = Math.min(chars.length, start + (args.max_chars ?? 12000)); if (start > chars.length) throw Error('Source window outside document'); return { document_id: await sha(paper.text), start, end, quote: chars.slice(start, end).join(''), next_start: end < chars.length ? end : null }; }
  const document = await parseDocument(paper.text, paper.format, paper.source);
  if (name === 'analyze_paper') { if (args.include_text) return document; return { ...document, text: undefined, nodes: document.nodes.map(({ text, ...node }) => node), characters: cp(paper.text).length, stateless: true }; }
  if (name === 'query_proof_dependencies') return reconstruct(document, args.annotations, args.targets);
  if (name === 'prepare_explanation_task') return prepareTask(args, document);
  return audit(document, args.annotations, args.baseline, args.candidate, args);
}

const versions = ['2024-11-05', '2025-03-26', '2025-06-18', '2025-11-25', '2026-07-28'];
const response = (body, status = 200, extra = {}) => new Response(body === null ? null : JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff', ...extra } });
const rpcResult = (id, result) => response({ jsonrpc: '2.0', id, result });
const rpcError = (id, code, message, status = 200) => response({ jsonrpc: '2.0', id: id ?? null, error: { code, message } }, status);
const textResult = (value, isError = false) => ({ content: [{ type: 'text', text: typeof value === 'string' ? value : JSON.stringify(value) }], ...(isError ? { isError: true } : {}) });
async function mcp(request) {
  if (request.method !== 'POST') return response({ error: 'Stateless endpoint supports POST only' }, 405, { Allow: 'POST' });
  if (!request.headers.get('content-type')?.toLowerCase().includes('application/json')) return response({ error: 'Use application/json' }, 415);
  const origin = request.headers.get('origin'); if (origin && origin !== new URL(request.url).origin) return response({ error: 'Invalid origin' }, 403);
  const protocol = request.headers.get('mcp-protocol-version'); if (protocol && !versions.includes(protocol)) return response({ error: 'Unsupported MCP protocol version' }, 400);
  const limit = 8 * 1024 * 1024; if (Number(request.headers.get('content-length') ?? 0) > limit) return response({ error: 'Request too large; 8 MiB limit' }, 413);
  let msg;
  try {
    const reader = request.body?.getReader(); if (!reader) return rpcError(null, -32700, 'Empty JSON body', 400);
    const chunks = []; let size = 0;
    while (true) { const { value, done } = await reader.read(); if (done) break; size += value.byteLength; if (size > limit) { await reader.cancel(); return response({ error: 'Request too large; 8 MiB limit' }, 413); } chunks.push(value); }
    const bytes = new Uint8Array(size); let pos = 0; for (const chunk of chunks) { bytes.set(chunk, pos); pos += chunk.length; } msg = JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(bytes));
  } catch { return rpcError(null, -32700, 'Invalid JSON', 400); }
  if (!msg || Array.isArray(msg) || msg.jsonrpc !== '2.0' || typeof msg.method !== 'string' || (msg.id !== undefined && typeof msg.id !== 'string' && (typeof msg.id !== 'number' || !Number.isFinite(msg.id)))) return rpcError(null, -32600, 'Invalid JSON-RPC request', 400);
  if (msg.id === undefined) return response(null, 202);
  const { id, method } = msg, params = msg.params ?? {}; if (!params || typeof params !== 'object' || Array.isArray(params)) return rpcError(id, -32602, 'params must be an object');
  if (method === 'server/discover') return rpcResult(id, { supportedVersions: ['2026-07-28'], capabilities: { tools: {} } });
  if (method === 'initialize') {
    if (!nonempty(params.protocolVersion) || !nonempty(params.clientInfo?.name) || !params.capabilities || typeof params.capabilities !== 'object') return rpcError(id, -32602, 'Missing initialization fields');
    return rpcResult(id, { protocolVersion: versions.includes(params.protocolVersion) ? params.protocolVersion : versions.at(-1), capabilities: { tools: {}, resources: {}, prompts: {} }, serverInfo: { name: 'mathematician-humanizer', version: DATA.version, title: 'Mathematician Humanizer v3' }, instructions: DATA.controller });
  }
  if (method === 'ping') return rpcResult(id, {});
  if (method === 'tools/list') return rpcResult(id, { tools });
  const resources = Object.entries(DATA.paths).map(([key, name]) => ({ uri: `humanizer://documents/${key}`, name, mimeType: 'text/plain' }));
  if (method === 'resources/list') return rpcResult(id, { resources });
  if (method === 'resources/templates/list') return rpcResult(id, { resourceTemplates: [] });
  if (method === 'resources/read') { const resource = resources.find(r => r.uri === params.uri); if (!resource) return rpcError(id, -32602, 'Unknown resource'); return rpcResult(id, { contents: [{ ...resource, text: DATA.documents[resource.uri.split('/').at(-1)] }] }); }
  if (method === 'prompts/list') return rpcResult(id, { prompts: [{ name: 'mathematician-humanizer', description: 'Compatibility short rewrite; use staged tools for papers.', arguments: [{ name: 'text', required: true }] }] });
  if (method === 'prompts/get') { if (params.name !== 'mathematician-humanizer') return rpcError(id, -32602, 'Unknown prompt'); try { const value = await callTool('prepare_mathematical_rewrite', params.arguments ?? {}); return rpcResult(id, { messages: [{ role: 'user', content: { type: 'text', text: JSON.stringify(value) } }] }); } catch (error) { return rpcError(id, -32602, error.message); } }
  if (method === 'tools/call') { try { return rpcResult(id, textResult(await callTool(params.name, params.arguments ?? {}))); } catch (error) { return rpcResult(id, textResult(error.message, true)); } }
  return rpcError(id, -32601, 'Method not found');
}
export default {
  async fetch(request) {
    const path = new URL(request.url).pathname;
    if (path === '/mcp' || path === '/mcp/') return mcp(request);
    if (path === '/health' && request.method === 'GET') return response({ status: 'ok', server: 'mathematician-humanizer', server_version: DATA.version, skill_version: DATA.version, prompt_version: DATA.prompt_version, preview: DATA.preview, source_commit: DATA.preview ? null : DATA.commit, base_commit: DATA.commit, transport: 'streamable-http', stateless: true, manuscript_storage: false, tools: tools.map(t => t.name), instrument_unicode_version: '15.0.0' });
    if (path === '/' && ['GET', 'HEAD'].includes(request.method)) return new Response(request.method === 'HEAD' ? null : HTML, { headers: { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff', 'Referrer-Policy': 'strict-origin-when-cross-origin' } });
    if (path === '/favicon.svg') return new Response('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect width="64" height="64" rx="14" fill="#283e36"/><text x="32" y="45" text-anchor="middle" font-size="42" fill="#f1eee6">∑</text></svg>', { headers: { 'Content-Type': 'image/svg+xml' } });
    return response({ error: 'Not found' }, 404);
  },
};
