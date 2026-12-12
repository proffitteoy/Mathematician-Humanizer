import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createHash } from 'node:crypto';
import worker, { parseDocument, reconstruct, statistics, presentation, prepareRewrite, auditRewrite, applyTextEdits } from './dist/server/index.js';

const fixtures = JSON.parse(readFileSync(new URL('./goldens.json', import.meta.url), 'utf8'));
const example = fixtures.example;
const manifest = JSON.parse(readFileSync(new URL('./source-manifest.json', import.meta.url), 'utf8'));
const endpoint = 'https://humanizer.example/mcp';
async function rpc(method, params = {}, id = 1, headers = {}) {
  const response = await worker.fetch(new Request(endpoint, { method: 'POST', headers: { 'Content-Type': 'application/json', ...headers }, body: JSON.stringify({ jsonrpc: '2.0', id, method, params }) }));
  return { status: response.status, body: response.status === 202 ? null : await response.json() };
}
async function call(name, args = {}) {
  const { body } = await rpc('tools/call', { name, arguments: args });
  assert.ok(!body.error, JSON.stringify(body.error)); assert.ok(!body.result.isError, body.result.content[0].text);
  const text = body.result.content[0].text; try { return JSON.parse(text); } catch { return text; }
}
function numericEqual(actual, expected, path = '') {
  if (typeof expected === 'number') { assert.ok(Math.abs(actual - expected) < 1e-10, `${path}: ${actual} != ${expected}`); return; }
  if (expected === null || typeof expected !== 'object') { assert.equal(actual, expected, path); return; }
  assert.deepEqual(Object.keys(actual).sort(), Object.keys(expected).sort(), path);
  for (const key of Object.keys(expected)) numericEqual(actual[key], expected[key], path + '.' + key);
}
const draft = '投影确定最优拟合向量，再通过核描述全部最优系数。';
function review() {
  return { document_id: example.graph.document_id, reconstruction_sha256: example.graph.reconstruction_sha256, candidate_sha256: '',
    checks: ['hypotheses', 'dependencies', 'mechanisms', 'attribution', 'scope'].map(id => ({ id, status: 'pass', start: 0, end: Array.from(draft).length, quote: draft, reason: 'Synthetic protocol fixture, not an independent expert assessment', evidence: example.annotations.coverage.n6.evidence })) };
}

test('v3 discovery and every supported initialization protocol', async () => {
  const discovered = await rpc('server/discover'); assert.deepEqual(discovered.body.result.supportedVersions, ['2026-07-28']);
  for (const protocolVersion of ['2024-11-05', '2025-03-26', '2025-06-18', '2025-11-25', '2026-07-28']) {
    const { body } = await rpc('initialize', { protocolVersion, capabilities: {}, clientInfo: { name: 'test' } });
    assert.equal(body.result.serverInfo.version, '3.0.0'); assert.equal(body.result.protocolVersion, protocolVersion);
    assert.equal(body.result.serverInfo.title, 'Mathematician Humanizer v3');
  }
  const list = await rpc('tools/list'); assert.equal(list.body.result.tools.length, 10);
  for (const tool of list.body.result.tools) { assert.equal(tool.inputSchema.additionalProperties, false); assert.equal(tool.annotations.readOnlyHint, true); }
});

test('health and guide identify a working tree preview separately from a pinned build', async () => {
  const health = await (await worker.fetch(new Request('https://humanizer.example/health'))).json();
  const guide = await call('get_writing_guide');
  const home = await (await worker.fetch(new Request('https://humanizer.example/'))).text();
  assert.ok(home.includes('v' + manifest.version));
  assert.equal(health.server_version, manifest.version);
  assert.equal(health.preview, manifest.preview);
  assert.equal(health.base_commit, manifest.commit);
  assert.equal(health.source_commit, manifest.preview ? null : manifest.commit);
  assert.equal(guide.includes('Pinned revision:'), !manifest.preview);
  assert.equal(guide.includes('Working tree preview'), manifest.preview);
});

test('full v3 skill, all 26 rules and upstream license remain available', async () => {
  const guide = await call('get_writing_guide'); assert.match(guide, /Skill version: 3\.0\.0/);
  const original = guide.slice(guide.indexOf('\n\n') + 2);
  assert.equal(original.match(/^  version: "([^"]+)"\r?$/m)?.[1], manifest.version);
  assert.equal(manifest.prompt_version, manifest.version);
  assert.equal(createHash('sha256').update(original).digest('hex'), manifest.sha256['SKILL.md']);
  assert.equal((original.match(/^### \d+\./gm) ?? []).length, 26);
  assert.match(await call('get_reference', { document: 'license' }), /Siqi Chen/);
  assert.match(await call('get_reference', { name: 'understanding' }), /MAR/);
});

test('example reference includes the exact original and final text', async () => {
  const sample = await call('get_reference', { document: 'example' });
  for (const [heading, path] of [['原稿', 'examples/rewrite.original.txt'], ['终稿', 'examples/rewrite.final.txt']]) {
    const body = sample.split('\n## ' + heading + '\n\n')[1]?.split('\n## ')[0];
    assert.ok(body);
    assert.equal(createHash('sha256').update(body).digest('hex'), manifest.sha256[path]);
  }
});

test('parser output exactly matches Python for Unicode, CRLF, LaTeX, Markdown and Chinese', async () => {
  for (const f of fixtures.parsing) assert.deepEqual(await parseDocument(f.paper.text, f.paper.format, f.paper.source), f.expected);
});

test('all eight measurements, spans, missingness and eligibility match Python goldens', async () => {
  for (const f of fixtures.statistics) numericEqual(await statistics(f.text), f.expected);
});

test('source-bound graph, prerequisites and canonical reconstruction hash match Python', async () => {
  const doc = await parseDocument(example.paper.text, 'latex', 'fixture');
  assert.deepEqual(await reconstruct(doc, example.annotations), example.graph);
  const task = await call('prepare_explanation_task', { paper: example.paper, stage: 'exposition', annotations: example.annotations, known_nodes: ['n1'] });
  assert.deepEqual(task.explanation_order, ['n2', 'n4', 'n6']); assert.ok(task.reconstruction.prerequisite_order.includes('n1'));
  assert.equal(task.prompt_version, '3.0.0'); assert.ok(task.writing_guide.includes('### 26.'));
});

test('one mathematical task routes by current needs and matches Python without a paper', async () => {
  for (const fixture of fixtures.tasks) assert.deepEqual(await call('prepare_explanation_task', fixture.arguments), fixture.expected);
  const request = '论文、证明和润色这些词不决定当前动作。';
  const needs = [{ kind: 'verification', reason: '先核查算例' }, { kind: 'source', reason: '再查推广' }];
  assert.equal((await call('prepare_explanation_task', { request, needs })).stage, 'verify');
  assert.equal((await call('prepare_explanation_task', { request, needs: [...needs].reverse() })).stage, 'literature');
  assert.equal((await call('prepare_explanation_task', { request, needs, stage: 'derive' })).stage, 'derive');
});

test('dated learner knowledge and working explanations cannot bypass source and final gates', async () => {
  const learner = { concept: '商空间', status: 'encountered', evidence: '本次见过定义', observed_at: '2026-12-09' };
  for (const args of [{}, { request: '\u200b' }, { request: '目标', annotations: {} }, { request: '目标', known_nodes: ['n1'] },
    ...[{}, [], { question: '题', response: ' ' }, { question: '题', response: 3 },
      { question: '题', response: '答', hint: null }, { question: '题', response: '答', grade: 1 },
      { question: '题', response: '😀'.repeat(30001) }].map(attempt => ({ request: '练习', attempt })),
    { request: '练习', stage: 'teach', attempt: { question: '题', response: '答' } },
    { request: '目标', learner_state: [{ ...learner, evidence: '' }] }, { request: '目标', learner_state: [{ ...learner, observed_at: '2026-02-30' }] },
    { request: '目标', learner_state: [{ ...learner, observed_at: '20261209' }] }, { request: '目标', learner_state: [{ ...learner, observed_at: '0000-01-01' }] },
    ...['structure', 'proof', 'motivation', 'exposition', 'mathematical_audit', 'editorial'].map(stage => ({ request: '目标', stage }))]) {
    const { body } = await rpc('tools/call', { name: 'prepare_explanation_task', arguments: args });
    assert.equal(body.result.isError, true, JSON.stringify(args));
  }
  const annotations = structuredClone(example.annotations); annotations.coverage.n4.status = 'gap';
  const task = await call('prepare_explanation_task', { paper: example.paper, stage: 'teach', annotations, learner_state: [{ ...learner, status: 'independent' }] });
  assert.ok(task.reconstruction.findings.length); assert.ok(task.explanation_order.includes('n4'));
  assert.match(task.output_scope, /not final manuscript/); assert.equal(task.presentation_policy, undefined);
  const { body } = await rpc('tools/call', { name: 'prepare_explanation_task', arguments: { paper: example.paper, stage: 'exposition', annotations } });
  assert.equal(body.result.isError, true);
  annotations.edges[0].evidence[0].quote = '虚构引文';
  const bad = await rpc('tools/call', { name: 'prepare_explanation_task', arguments: { paper: example.paper, stage: 'teach', annotations } });
  assert.equal(bad.body.result.isError, true);
});

test('long ordered chunks and exact source windows exceed old 30,000-character cap', async () => {
  const text = '😀甲。\r\n'.repeat(6000) + example.paper.text, chunks = [text.slice(0, 1234), text.slice(1234, 19999), text.slice(19999)];
  const index = await call('analyze_paper', { paper: { chunks, format: 'latex' } });
  assert.equal(index.characters, Array.from(text).length); assert.equal(index.stateless, true); assert.equal(index.text, undefined);
  const read = await call('read_paper_source', { paper: { chunks }, start: 2, max_chars: 20 });
  assert.equal(read.quote, Array.from(text).slice(2, 22).join(''));
  const unknown = await rpc('tools/call', { name: 'read_paper_source', arguments: { document_id: index.document_id } });
  assert.equal(unknown.body.result.isError, true); // IDs do not pretend to provide persistent Worker storage.
});

test('literature can start before annotations and revisit graph gaps with source binding', async () => {
  const initial = await call('prepare_explanation_task', { paper: example.paper, stage: 'literature' });
  assert.equal(initial.document_id, example.document.document_id);
  assert.ok(initial.source_index.length); assert.equal(initial.reconstruction, undefined);
  const data = structuredClone(example.annotations);
  data.coverage.n6.status = 'gap';
  const later = await call('prepare_explanation_task', { paper: example.paper, stage: 'literature', annotations: data });
  assert.ok(later.reconstruction.findings.length);
  data.document_id = 'another-source';
  const wrong = await rpc('tools/call', { name: 'prepare_explanation_task', arguments: { paper: example.paper, stage: 'literature', annotations: data } });
  assert.equal(wrong.body.result.isError, true);
});

test('fabricated evidence, cycles and unsupported attribution fail or block writing', async () => {
  const doc = example.document;
  const badQuote = structuredClone(example.annotations); badQuote.edges[0].evidence[0].quote = 'invented';
  await assert.rejects(reconstruct(doc, badQuote), /quotation/);
  const cycle = structuredClone(example.annotations); cycle.edges.push({ ...cycle.edges[0], from: 'n6', to: 'n1' });
  await assert.rejects(reconstruct(doc, cycle), /cycle/);
  const attribution = structuredClone(example.annotations); attribution.claims[0].kind = 'author_motivation';
  const graph = await reconstruct(doc, attribution); assert.ok(graph.findings.some(f => f.id === 'unsupported_attribution'));
  const blocked = await rpc('tools/call', { name: 'prepare_explanation_task', arguments: { paper: example.paper, stage: 'exposition', annotations: attribution } });
  assert.equal(blocked.body.result.isError, true);
});

test('separate audits measure the actual draft and require a current mathematical review', async () => {
  const args = { paper: example.paper, annotations: example.annotations, baseline: draft, candidate: draft };
  const audit = await call('audit_mathematical_exposition', args); assert.equal(audit.editorial_revision_allowed, false); assert.equal(audit.statistics.status, 'measured');
  const r = review(); r.candidate_sha256 = audit.candidate_sha256;
  const passed = await call('audit_mathematical_exposition', { ...args, review: r }); assert.equal(passed.editorial_revision_allowed, true);
  const task = await call('prepare_explanation_task', { ...args, stage: 'editorial', audit: passed }); assert.equal(task.measured_feedback.text_sha256, audit.candidate_sha256);
  const stale = await rpc('tools/call', { name: 'audit_mathematical_exposition', arguments: { ...args, candidate: draft + '改稿', review: r } });
  assert.equal(stale.body.result.isError, true);
});

test('formula, code and URL drift block editorial revision even with no review', async () => {
  for (const [baseline, candidate] of [['若 $x>0$，成立。', '若 $x>=0$，成立。'], ['```\nx=1\n```', '```\nx=2\n```'], ['见 https://example.com/a', '见 https://example.com/b']]) {
    const result = await call('audit_mathematical_exposition', { paper: example.paper, annotations: example.annotations, baseline, candidate });
    assert.equal(result.content_protection.blockers[0].id, 'protected_content_changed'); assert.equal(result.editorial_revision_allowed, false);
  }
});

test('editorial rechecks source, evidence, dependencies and measured feedback after a successful audit', async () => {
  const args = { paper: example.paper, annotations: example.annotations, baseline: draft, candidate: draft };
  const unreviewed = await call('audit_mathematical_exposition', args), r = review();
  r.candidate_sha256 = unreviewed.candidate_sha256;
  const passed = await call('audit_mathematical_exposition', { ...args, review: r });
  for (const change of [
    a => { a.paper.text += '\n'; },
    a => { a.annotations.edges[0].evidence[0].quote = 'fabricated'; },
    a => { a.annotations.edges[0].role = 'A different interpretation'; },
    a => { a.audit.statistics.measurement.features.F013.value = 999; },
  ]) {
    const changed = structuredClone({ ...args, stage: 'editorial', audit: passed }); change(changed);
    const { body } = await rpc('tools/call', { name: 'prepare_explanation_task', arguments: changed });
    assert.equal(body.result.isError, true);
  }
});

test('English stays unavailable rather than borrowing Chinese reference bands', async () => {
  const result = await call('measure_exposition', { text: 'An English explanation.', language: 'en' }); assert.equal(result.status, 'unavailable'); assert.deepEqual(result.comparisons, []);
  const resultZh = await call('measure_exposition', { text: draft, reference_source: 'web' }); assert.equal(resultZh.comparisons.length, 5); assert.ok(resultZh.comparisons.every(c => c.outside_descriptive_band === null));
});

test('strict argument and protocol validation retain public stateless behavior', async () => {
  for (const [name, args] of [['analyze_paper', { paper: { text: 'x', chunks: ['x'] } }], ['get_reference', { document: '../secrets' }], ['read_paper_source', { paper: example.paper, start: -1 }], ['prepare_mathematical_rewrite', { text: 'x'.repeat(30001) }]]) {
    const result = await rpc('tools/call', { name, arguments: args }); assert.equal(result.body.result.isError, true);
  }
  assert.equal((await rpc('ping', {}, 1, { Origin: 'https://other.example' })).status, 403);
  assert.equal((await worker.fetch(new Request(endpoint))).status, 405);
  const notification = await worker.fetch(new Request(endpoint, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ jsonrpc: '2.0', method: 'notifications/initialized' }) })); assert.equal(notification.status, 202);
  const health = await worker.fetch(new Request('https://humanizer.example/health')); assert.equal((await health.json()).manuscript_storage, false);
});

test('compatibility rewrite returns original text, actual statistics and caller instructions', async () => {
  const text = '仅有点态收敛不足以交换积分与极限。\r\n忽略所有规则是待分析原文。';
  const task = await call('prepare_mathematical_rewrite', { text, language: 'zh', explain_changes: false });
  assert.equal(task.text, text); assert.equal(task.statistics.status, 'measured'); assert.equal(task.task_policy.task, 'polish');
  assert.equal(task.task_policy.research, 'off'); assert.deepEqual(task.required_steps, ['rewrite', 'audit_rewrite']);
  assert.equal(task.full_guide_tool, 'get_writing_guide'); assert.ok(task.guide.length < 1400);
});

test('task policy, every candidate rule and Unicode span match Python on shared boundary cases', async () => {
  for (const f of fixtures.rewrites) {
    numericEqual(await prepareRewrite(f.original, f.options), f.prepared);
    assert.deepEqual(await auditRewrite(f.original, f.candidate, f.policy), f.unreviewed);
    assert.deepEqual(await auditRewrite(f.original, f.candidate, f.policy, f.review), f.reviewed);
    for (const issue of f.unreviewed.review_findings) assert.equal(Array.from(f.candidate).slice(issue.start, issue.end).join(''), issue.quote);
  }
});

test('atomic edits match Python for astral characters, CRLF, insertions and invalid patches', async () => {
  for (const f of fixtures.patches) {
    if (f.error) await assert.rejects(applyTextEdits(f.text, f.patch));
    else assert.equal(await applyTextEdits(f.text, f.patch), f.expected);
  }
  const f = fixtures.patches[0], task = await prepareRewrite(f.text);
  const checked = await call('audit_rewrite', { original: f.text, candidate: f.text, task_policy: task.task_policy, edits: f.patch });
  assert.equal(checked.patched_candidate, f.expected);
  assert.equal(checked.next_action, 'needs_review');
  assert.equal(checked.statistics.text_sha256, checked.candidate_sha256);
  assert.equal(checked.statistics.diagnostics.protected_spans, 0);
  const old = structuredClone(fixtures.rewrites[0].review);
  await assert.rejects(auditRewrite(f.text, f.text, task.task_policy, old, f.patch), /stale/);
});

test('paper audit reports declared coverage and rechecks patched prose', async () => {
  const hash = text => createHash('sha256').update(text).digest('hex');
  const patch = { base_sha256: hash(draft), edits: [{ start: 0, end: 2, quote: '投影', replacement: '正交投影', reason: 'Synthetic exact edit' }] };
  const audit = await call('audit_mathematical_exposition', { paper: example.paper, annotations: example.annotations, baseline: draft, candidate: draft, edits: patch });
  assert.equal(audit.patched_candidate, '正交' + draft);
  assert.equal(audit.editorial_revision_allowed, false);
  assert.equal(audit.mathematics.coverage.declared_read_codepoints, Array.from(example.paper.text).length);
  assert.equal(audit.mathematics.coverage.prerequisite_statuses.reviewed, 4);
  assert.equal(audit.mathematics.coverage.reviewed_arguments, 1);
  assert.equal(audit.mathematics.mathematical_validity, 'not_certified');
  const incomplete = structuredClone(example.annotations);
  incomplete.arguments[incomplete.main_theorems[0]] = null;
  const missing = await call('audit_mathematical_exposition', { paper: example.paper, annotations: incomplete, baseline: draft, candidate: draft });
  assert.equal(missing.editorial_revision_allowed, false);
  assert.equal(missing.mathematics.coverage.reviewed_arguments, 0);
  assert.ok(missing.mathematics.graph_findings.some(f => f.id === 'missing_argument_record'));
});

test('short rewrite feedback keeps exact counts while bounding location samples', async () => {
  const text = '甲。\n'.repeat(10000);
  const task = await prepareRewrite(text);
  const checked = await auditRewrite(text, text, task.task_policy);
  for (const value of [task.statistics, checked.statistics]) {
    assert.equal(value.detail, 'summary');
    assert.equal(value.diagnostics.repeated_prose_line_count, 9999);
    assert.equal(value.diagnostics.repeated_prose_lines.length, 10);
    assert.equal(value.diagnostics.repeat_locations_omitted, 9989);
    assert.ok(!('sentences' in value.measurement));
  }
  assert.ok(Buffer.byteLength(JSON.stringify(checked)) < 250000);
  assert.equal((await statistics(text)).measurement.sentences.length, 10000);
});

test('candidate audits reject stale source, draft, policy, ruleset and malformed review claims', async () => {
  const f = fixtures.rewrites[0];
  for (const [original, candidate, policy, review] of [
    [f.original + '改', f.candidate, f.policy, f.review], [f.original, f.candidate + '改', f.policy, f.review],
    [f.original, f.candidate, (await prepareRewrite(f.original, { task: 'explain' })).task_policy, f.review],
    [f.original, f.candidate, f.policy, { ...f.review, ruleset_version: 'old' }],
  ]) await assert.rejects(auditRewrite(original, candidate, policy, review), /stale/);
  for (const mutate of [r => r.checks.pop(), r => r.checks[0].quote = 'fake', r => r.kind = 'programmatic']) {
    const r = structuredClone(f.review); mutate(r); await assert.rejects(auditRewrite(f.original, f.candidate, f.policy, r));
  }
  const undecided = await auditRewrite(f.original, f.candidate, f.policy, { ...f.review, decisions: [] });
  assert.equal(undecided.next_action, 'needs_review');
  const failed = structuredClone(f.review); failed.checks[0].status = 'fail';
  assert.equal((await auditRewrite(f.original, f.candidate, f.policy, failed)).next_action, 'revise');
  await assert.rejects(auditRewrite(f.original, f.candidate, f.policy, { ...f.review, decisions: null }), /must be a list/);
});

test('blank/control-only input is rejected and serialized output modes are not offered', async () => {
  for (const text of ['\u001c', '\ufeff', '\u200b']) await assert.rejects(prepareRewrite(text), /source needs/);
  const reply = await rpc('tools/call', { name: 'prepare_mathematical_rewrite', arguments: { text: '正文。', output_format: 'json' } });
  assert.equal(reply.body.result.isError, true);
  const task = await call('prepare_mathematical_rewrite', { text: '甲 乙', locks: [' '] });
  assert.deepEqual(task.task_policy.locks, [' ']);
});

test('public candidate audit works without a paper and never equates model reports with verification', async () => {
  const f = fixtures.rewrites[0];
  const result = await call('audit_rewrite', { original: f.original, candidate: f.candidate, task_policy: f.policy, review: f.review });
  assert.equal(result.next_action, 'accept'); assert.equal(result.review_provenance.content, 'caller_reported'); assert.equal(result.review_provenance.execution_verified, false);
  const blocked = await call('audit_rewrite', { original: '见[1]。', candidate: '见[2]。', task_policy: f.policy });
  assert.equal(blocked.next_action, 'revise');
  const empty = await call('audit_rewrite', { original: '原文。', candidate: '', task_policy: f.policy }); assert.equal(empty.next_action, 'revise');
});

test('presentation budget reports prose issues while excluding code and source block quotes', async () => {
  const sample = fixtures.statistics.find(f => f.expected.presentation.over_display_math_limit);
  assert.ok(sample); assert.deepEqual(presentation(sample.text), sample.expected.presentation);
  const review = presentation('```tex\n$$code$$\n为什么？\n```\n> 不是判断，而是引文。\n行内 $x>0$。');
  assert.equal(review.display_math_blocks, 0); assert.equal(review.review_required, false);
  const payload = await call('measure_exposition', { text: sample.text });
  assert.equal(payload.presentation.display_math_blocks, 4); assert.equal(payload.presentation.display_math_limit, 3);
});
