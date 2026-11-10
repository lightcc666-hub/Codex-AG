// Node React SSR and bounded hook tests. No browser, SDK, network or database.
import test from 'node:test';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {mkdirSync, mkdtempSync, readFileSync, writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {resolve, join} from 'node:path';
import {createHash} from 'node:crypto';
import ts from 'typescript';
import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
const require = createRequire(import.meta.url), base = resolve(process.env.RAW_PREVIEW_CACHE || tmpdir());
assert.ok(base === '/tmp' || base.startsWith('/tmp/'));
mkdirSync(base, {recursive: true}); const cache = mkdtempSync(join(base, 'raw-preview-'));
writeFileSync(join(cache, 'package.json'), '{"type":"commonjs"}', {flag: 'wx'});
for (const [name, ext] of [['RawPreview', 'tsx'], ['RawData', 'tsx'], ['api', 'ts'], ['ui', 'tsx']]) {
  let output = ts.transpileModule(readFileSync(new URL(`../src/${name}.${ext}`, import.meta.url), 'utf8'), {compilerOptions: {jsx: ts.JsxEmit.ReactJSX, target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, esModuleInterop: true}}).outputText;
  for (const dep of ['react', 'react/jsx-runtime', 'lucide-react']) output = output.replaceAll(`require("${dep}")`, `require(${JSON.stringify(require.resolve(dep))})`);
  writeFileSync(join(cache, `${name}.js`), output, {flag: 'wx'});
}
const api = require(join(cache, 'api.js')), view = require(join(cache, 'RawPreview.js')), oldView = require(join(cache, 'RawData.js'));
function nodes(x) {return Array.isArray(x) ? x.flatMap(nodes) : React.isValidElement(x) ? [x, ...nodes(x.props.children)] : [];}
function text(x) {return Array.isArray(x) ? x.map(text).join('') : React.isValidElement(x) ? text(x.props.children) : typeof x === 'string' ? x : '';}
function hooks(component, props) {
  const slots = [], effects = []; let closed = false;
  function draw() {
    let i = 0; const pending = [], saved = [React.useState, React.useEffect, React.useRef, React.useContext];
    React.useState = initial => {const n = i++; if (!(n in slots)) slots[n] = typeof initial === 'function' ? initial() : initial; return [slots[n], next => {slots[n] = typeof next === 'function' ? next(slots[n]) : next;}];};
    React.useRef = initial => {const n = i++; if (!(n in slots)) slots[n] = {current: initial}; return slots[n];};
    React.useContext = () => () => {};
    React.useEffect = (create, deps) => {const n = i++, old = effects[n]; if (!old || deps.some((v, j) => !Object.is(v, old.deps[j]))) pending.push(() => {old?.cleanup?.(); effects[n] = {deps, cleanup: create()};});};
    let tree; try {tree = component(props);} finally {[React.useState, React.useEffect, React.useRef, React.useContext] = saved;}
    if (!closed) pending.forEach(fn => fn()); return tree;
  }
  function find(predicate) {const node = nodes(draw()).find(predicate); assert.ok(node, 'missing UI node: ' + String(predicate)); return node;}
  return {draw, find, html: () => renderToStaticMarkup(draw()), button: label => find(n => n.type === 'button' && text(n).includes(label)),
    change(label, value) {find(n => n.props['aria-label'] === label).props.onChange({target: {value}});},
    submit() {find(n => n.type === 'form').props.onSubmit({preventDefault() {}});},
    async wait(predicate) {const limit = Date.now() + 2000; while (Date.now() < limit) {draw(); if (predicate()) return; await new Promise(resolve => setTimeout(resolve, 2));} throw Error('bounded preview UI wait expired');},
    close() {closed = true; for (const e of effects) e?.cleanup?.();}};
}
const sha = value => createHash('sha256').update(value).digest('hex');
const references = {data: {items: [{id: 'ref_' + 'f'.repeat(24), name: '自编参考', synthetic: true}]}, loading: false, error: null, refresh() {}};
function stored(body) {
  const bytes = Buffer.from(body.content_base64, 'base64'), declaration = {...body, raw_sha256: sha(bytes)}; delete declaration.content_base64;
  return {...declaration, id: 'raw_' + sha(JSON.stringify(declaration)).slice(0, 24), declaration, received_at: '2026-11-10T09:00:00+00:00', size_bytes: bytes.length, immutable: true, provider_verified: false, duplicate: false};
}
function preview(raw, url = '') {
  const query = new URL(url || '/preview', 'http://synthetic.invalid').searchParams, units = query.has('volume'), ref = query.get('reference_version_id');
  return {schema: 'raw-intake-preview-v1', id: raw.id, raw_sha256: raw.raw_sha256, server_received_at: raw.received_at, row_count: 1,
    status: units && ref ? 'CHECKS_PASSED' : 'BLOCKED', issues: [...(!units ? [{code: 'UNITS_REQUIRED', message: '请明确单位，不自动推断。', fields: ['volume', 'amount', 'price']}] : []), ...(!ref ? [{code: 'REFERENCE_REQUIRED', message: '请明确参考版本。'}] : [])],
    warnings: [{code: 'PERMISSION_UNVERIFIED', message: '来源、许可和供应商首次可得时间均未外部核验。'}],
    reference: ref ? {id: ref, sha256: 'f'.repeat(64), server_registered_at: '2026-11-10T09:00:00+00:00', authority: 'IMPORTER_ASSERTED_UNVERIFIED'} : null,
    timing: {declared_available_at_first: '2025-01-02T15:01:00+08:00', declared_available_at_last: '2025-01-02T15:01:00+08:00', provider_first_availability_verified: false},
    checks: {format: 'PASS', units: units ? 'PASS' : 'NOT_RUN', reference: ref ? 'PASS' : 'NOT_RUN'}, provided_fields: ['symbol', 'date'], normalized_rows_sha256: units ? 'e'.repeat(64) : null,
    limits: {bytes: 65536, rows: 128, reference_bytes: 262144, json_depth: 8, date_span_days: 366}, published: false, authorization: 'UNVERIFIED', provider_verified: false,
    real_runtime_enabled: false, effective_forward_days: 0, live_enabled: false, broker_calls: 0};
}
let identityCount = 0;
async function scene(run, props = {}) {
  const old = [globalThis.fetch, globalThis.sessionStorage], values = new Map(), calls = [], originals = new Map(), used = [];
  globalThis.sessionStorage = {getItem: key => values.get(key) ?? null, setItem: (key, value) => values.set(key, String(value))}; sessionStorage.setItem(api.TOKEN_KEY, 'synthetic-preview-' + ++identityCount);
  let intercept;
  globalThis.fetch = async (url, options) => {
    assert.ok(url.startsWith('/api/v1/data/raw-files')); const call = {url, ...options}; calls.push(call);
    if (intercept) {const response = await intercept(call); if (response !== undefined) return response;}
    if (options.method === 'POST') {assert.equal(url, '/api/v1/data/raw-files'); const raw = stored(JSON.parse(options.body)); originals.set(raw.id, raw); return new Response(JSON.stringify(raw), {status: 201});}
    assert.equal(options.method, 'GET'); const id = url.split('/')[5]; assert.ok(originals.has(id)); return new Response(JSON.stringify(preview(originals.get(id), url)), {status: 200});
  };
  const h = hooks(view.RawPreview, {references, onUseOriginal: raw => used.push(raw), ...props});
  try {h.draw(); await run({h, calls, originals, used, intercept: fn => {intercept = fn;}});} finally {h.close(); [globalThis.fetch, globalThis.sessionStorage] = old;}
}
function fill(h, file = new File(['[{"symbol":"SH.600000"}]'], 'self-authored.json', {type: 'application/json'})) {
  h.find(n => n.props['aria-label'] === '预检原文件').props.onChange({target: {files: [file]}});
  h.change('预检文件格式', 'json'); h.change('预检来源声明', 'self-authored fixture'); h.change('预检授权说明', 'self-authored synthetic only'); h.change('预检数据性质', 'true');
}
const posts = calls => calls.filter(c => c.method === 'POST');
const hasResult = h => h.html().includes('aria-label="原件非发布预检结果"');
const waitUnits = h => h.wait(() => hasResult(h) && h.html().includes('UNITS_REQUIRED'));

test('save without name, reference or units performs one upload and read-only missing-field preview', () => scene(async ({h, calls, used}) => {
  fill(h); h.submit(); h.submit(); await waitUnits(h);
  assert.equal(posts(calls).length, 1); assert.equal(calls.filter(c => c.method === 'GET').length, 1); assert.ok(!calls.at(-1).url.includes('?'));
  const result = h.html(); for (const s of ['REFERENCE_REQUIRED', '未发布快照', '有效前向日 0', '原件仍保留', '不猜测', '不会靠默认值判定合格']) assert.ok(result.includes(s), s);
  assert.equal(used.length, 0); h.button('仅带入下方换算表单').props.onClick(); assert.equal(used.length, 1);
  assert.ok(calls.every(c => !c.url.includes('normalization') && !c.url.includes('plans')));
}));
test('parameter changes hide old results and complete units/reference are sent only by GET', () => scene(async ({h, calls}) => {
  fill(h); h.submit(); await waitUnits(h);
  h.change('预检成交量单位', 'shares'); assert.ok(!h.html().includes('原件非发布预检结果')); h.submit(); await waitUnits(h);
  assert.ok(!calls.at(-1).url.includes('volume='));
  h.change('预检成交额单位', 'THOUSAND_CNY'); h.change('预检价格单位', 'CNY_PER_SHARE'); h.change('预检参考版本', references.data.items[0].id);
  h.submit(); await h.wait(() => h.html().includes('本地结构检查通过（未发布、非授权）'));
  const query = new URL(calls.at(-1).url, 'http://synthetic.invalid').searchParams;
  assert.equal(query.get('volume'), 'shares'); assert.equal(query.get('amount'), 'THOUSAND_CNY'); assert.equal(query.get('price'), 'CNY_PER_SHARE'); assert.equal(query.get('reference_version_id'), references.data.items[0].id); assert.equal(posts(calls).length, 1);
}));
test('lots require explicit 100-share confirmation and never infer a missing factor', () => scene(async ({h, calls}) => {
  fill(h); h.change('预检成交量单位', 'lots'); h.change('预检成交额单位', 'CNY'); h.change('预检价格单位', 'CNY_PER_SHARE'); h.submit(); await waitUnits(h);
  assert.ok(!calls.at(-1).url.includes('shares_per_lot'));
  h.change('预检每手股数', '100'); h.submit(); await h.wait(() => calls.at(-1).url.includes('shares_per_lot=100') && h.html().includes('REFERENCE_REQUIRED'));
  assert.equal(posts(calls).length, 1);
}));
test('raw identity, actual reception and all closed flags are validated before rendering', () => {
  const raw = stored({file_name: 'x.json', format: 'json', content_base64: 'W10=', source: 'synthetic', license: 'self-authored', synthetic: true});
  for (const mutate of [x => {x.id = 'other';}, x => {x.raw_sha256 = '0'.repeat(64);}, x => {x.server_received_at = '2025-01-01T00:00:00Z';}, x => {x.published = true;}, x => {x.authorization = 'VERIFIED';}, x => {x.provider_verified = true;}, x => {x.real_runtime_enabled = true;}, x => {x.effective_forward_days = 1;}, x => {x.live_enabled = true;}, x => {x.broker_calls = 1;}, x => {delete x.limits;}, x => {x.issues.push(null);}, x => {x.timing.provider_first_availability_verified = true;}]) {
    const value = preview(raw); mutate(value); assert.equal(view.validRawPreview(value, raw), false);
    assert.ok(renderToStaticMarkup(React.createElement(view.RawPreviewResult, {data: value, raw})).includes('拒绝展示预检成功'));
  }
  const value = preview(raw); value.row_count = null; value.timing = null; value.checks.format = 'FAIL';
  assert.equal(view.validRawPreview(value, raw), true); assert.ok(renderToStaticMarkup(React.createElement(view.RawPreviewResult, {data: value, raw})).includes('无法完整解析'));
});
test('unknown upload locks its declaration and retries only the original identity/body/key', () => scene(async ({h, calls, intercept}) => {
  fill(h); let lost = true; intercept(call => {if (call.method === 'POST' && lost) {lost = false; throw Error('secret-token /private/path');}});
  h.submit(); await h.wait(() => h.html().includes('CONNECTION_ERROR')); const original = sessionStorage.getItem(api.TOKEN_KEY);
  assert.ok(h.find(n => n.type === 'fieldset').props.disabled); assert.ok(!h.html().includes('secret-token'));
  sessionStorage.setItem(api.TOKEN_KEY, 'synthetic-other-owner'); h.submit(); await h.wait(() => h.html().includes('ORIGINAL_IDENTITY_REQUIRED')); assert.equal(posts(calls).length, 1);
  sessionStorage.setItem(api.TOKEN_KEY, original); h.submit(); await waitUnits(h);
  const attempts = posts(calls); assert.equal(attempts.length, 2); assert.ok(attempts[0].body === attempts[1].body); assert.ok(attempts[0].headers['Idempotency-Key'] === attempts[1].headers['Idempotency-Key']); assert.ok(attempts[0].headers.Authorization === attempts[1].headers.Authorization);
}));
test('unknown preview upload also blocks a different upload through the existing conversion form', () => scene(async ({h, calls, intercept}) => {
  fill(h); let lost = true; intercept(call => {if (call.method === 'POST' && lost) {lost = false; throw Error('controlled lost raw upload');}});
  h.submit(); await h.wait(() => h.html().includes('CONNECTION_ERROR'));
  const old = hooks(oldView.RawData, {references, onCreated() {assert.fail('unknown raw upload cannot publish');}});
  try {
    old.find(n => n.type === 'input' && n.props.type === 'file').props.onChange({target: {files: [new File(['[]'], 'different.json')]}});
    for (const [label, value] of [['原始文件格式', 'json'], ['原文件来源', 'different-source'], ['原文件授权说明', 'self-authored'], ['原文件数据性质', 'true']]) old.find(n => n.props.label === label).props.children.props.onChange({target: {value}});
    old.submit(); await old.wait(() => old.html().includes('已有原件上传结果尚未确认')); assert.equal(posts(calls).length, 1);
    const original = sessionStorage.getItem(api.TOKEN_KEY); sessionStorage.setItem(api.TOKEN_KEY, 'synthetic-different-identity'); old.submit(); await new Promise(resolve => setImmediate(resolve)); assert.equal(posts(calls).length, 1);
    sessionStorage.setItem(api.TOKEN_KEY, original); h.submit(); await waitUnits(h); assert.equal(posts(calls).length, 2);
  } finally {old.close();}
}));
test('selected reference may remain NOT_RUN/null when prerequisites are missing', () => scene(async ({h, originals, intercept}) => {
  fill(h); h.change('预检参考版本', references.data.items[0].id);
  intercept(call => {if (call.method === 'GET') {const raw = [...originals.values()][0]; return new Response(JSON.stringify(preview(raw)), {status: 200});}});
  h.submit(); await waitUnits(h); assert.ok(h.html().includes('未绑定参考版本')); assert.ok(!h.html().includes('RAW_PREVIEW_RESPONSE_INVALID'));
}));
test('GET retry is unrestricted by mutation locks, hides failures, and a late older response cannot win', () => scene(async ({h, calls, originals, intercept}) => {
  fill(h); h.submit(); await waitUnits(h); const raw = [...originals.values()][0], waiting = [];
  intercept(call => call.method === 'GET' ? new Promise(resolve => waiting.push({call, resolve})) : undefined);
  h.submit(); h.submit(); await h.wait(() => waiting.length === 2); assert.ok(!h.button('只读重新预检').props.disabled); assert.ok(!h.html().includes('原件非发布预检结果'));
  waiting[1].resolve(new Response(JSON.stringify({detail: {code: 'RAW_INTEGRITY', message: 'secret-token /private/path'}}), {status: 409}));
  await h.wait(() => h.html().includes('RAW_INTEGRITY')); waiting[0].resolve(new Response(JSON.stringify(preview(raw)), {status: 200})); await new Promise(resolve => setImmediate(resolve));
  assert.ok(!h.html().includes('原件非发布预检结果')); assert.ok(!h.html().includes('secret-token'));
  intercept(undefined); h.submit(); await waitUnits(h); assert.equal(posts(calls).length, 1);
}));
test('input changes, identity changes and unmount reject late GET results', () => scene(async ({h, calls, originals, used, intercept}) => {
  fill(h); h.submit(); await waitUnits(h); const raw = [...originals.values()][0], waiting = [];
  const staleUse = h.button('仅带入下方换算表单').props.onClick;
  intercept(call => call.method === 'GET' ? new Promise(resolve => waiting.push(resolve)) : undefined);
  h.submit(); await h.wait(() => waiting.length === 1); h.change('预检参考版本', references.data.items[0].id);
  waiting[0](new Response(JSON.stringify(preview(raw)), {status: 200})); await new Promise(resolve => setImmediate(resolve)); assert.ok(!h.html().includes('原件非发布预检结果'));
  staleUse(); assert.equal(used.length, 0);
  h.submit(); await h.wait(() => waiting.length === 2); waiting[1](new Response(JSON.stringify(preview(raw)), {status: 200})); await waitUnits(h);
  const currentUse = h.button('仅带入下方换算表单').props.onClick; sessionStorage.setItem(api.TOKEN_KEY, 'synthetic-changed-identity'); currentUse(); assert.equal(used.length, 0); assert.ok(h.html().includes('IDENTITY_CHANGED_PREVIEW_HIDDEN'));
  h.submit(); await h.wait(() => waiting.length === 3); h.close(); waiting[2](new Response(JSON.stringify(preview(raw)), {status: 200})); await new Promise(resolve => setImmediate(resolve)); assert.ok(!h.html().includes('原件非发布预检结果')); assert.equal(posts(calls).length, 1);
}));
test('oversize file and unreadable file produce safe codes before any POST', () => scene(async ({h, calls}) => {
  fill(h, new File(['a'.repeat(65537)], 'too-large.json')); h.submit(); await h.wait(() => h.html().includes('RAW_PREVIEW_SIZE_LIMIT')); assert.equal(posts(calls).length, 0);
  fill(h, {size: 2, name: 'bad.json', async arrayBuffer() {throw Error('secret-token /private/file');}}); h.submit(); await h.wait(() => h.html().includes('RAW_PREVIEW_REQUEST_FAILED')); assert.equal(posts(calls).length, 0); assert.ok(!h.html().includes('secret-token'));
}));
test('choosing another original remounts the native file input and permits selecting the same file again', () => scene(async ({h, calls}) => {
  const file = new File(['[{"symbol":"SH.600000"}]'], 'same-original.json', {type: 'application/json'});
  fill(h, file); const before = h.find(n => n.props['aria-label'] === '预检原文件').key;
  h.submit(); await waitUnits(h); const count = calls.length;
  h.button('另行选择原件').props.onClick();
  assert.notEqual(h.find(n => n.props['aria-label'] === '预检原文件').key, before);
  assert.equal(calls.length, count); assert.ok(!hasResult(h));
  h.find(n => n.props['aria-label'] === '预检原文件').props.onChange({target: {files: [file]}});
  h.submit(); await waitUnits(h); assert.equal(posts(calls).length, 2);
  assert.ok(posts(calls).every(call => call.body === posts(calls)[0].body));
}));
test('explicit useOriginal only prefills immutable metadata in the old publication form', () => {
  const raw = stored({file_name: 'x.json', format: 'json', content_base64: 'W10=', source: 'synthetic-source', license: 'self-authored', synthetic: true}), created = [];
  const h = hooks(oldView.RawData, {references, onCreated: id => created.push(id)});
  try {
    const starter = h.find(n => n.type === view.RawPreview); starter.props.onUseOriginal(raw);
    const tree = h.draw(); assert.ok(nodes(tree).some(n => n.type === 'fieldset' && n.props.disabled === true));
    assert.ok(nodes(tree).some(n => n.type === 'input' && n.props.value === 'synthetic-source')); assert.equal(created.length, 0);
    assert.ok(nodes(tree).some(n => n.type === 'input' && n.props.value === '' && n.props.maxLength === 120));
    assert.ok(nodes(tree).some(n => n.type === 'select' && n.props.required && n.props.value === ''));
  } finally {h.close();}
});
test('carry into old form can be disabled without blocking read-only retries', () => scene(async ({h, calls, used}) => {
  fill(h); h.submit(); await waitUnits(h);
  assert.ok(h.button('仅带入下方换算表单').props.disabled); h.button('仅带入下方换算表单').props.onClick(); assert.equal(used.length, 0);
  assert.ok(!h.button('只读重新预检').props.disabled); h.submit(); await h.wait(() => calls.filter(c => c.method === 'GET').length === 2); assert.equal(posts(calls).length, 1);
}, {useDisabled: true}));
test('optional actual API preview fixture obeys the same bound identities', {skip: !process.env.RAW_PREVIEW_FIXTURE}, () => {
  const fixture = JSON.parse(readFileSync(process.env.RAW_PREVIEW_FIXTURE, 'utf8')); assert.ok(fixture.raw);
  const keys = ['result', 'without_units', 'with_units', 'with_reference'].filter(k => fixture[k]); assert.ok(keys.length > 0);
  for (const key of keys) {assert.equal(view.validRawPreview(fixture[key], fixture.raw), true, key); assert.ok(renderToStaticMarkup(React.createElement(view.RawPreviewResult, {data: fixture[key], raw: fixture.raw})).includes('未发布快照'));}
});
console.log('raw preview transpile cache: ' + cache);
