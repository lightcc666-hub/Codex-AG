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
  return {...declaration, id: 'raw_' + sha(JSON.stringify(declaration)).slice(0, 24), declaration, received_at: '2026-11-10T09:00:00+00:00', size_bytes: bytes.length, immutable: true, provider_verified: false, provenance: body.synthetic ? 'synthetic_fixture' : 'manual_declaration', duplicate: false};
}
function preview(raw, url = '') {
  const query = new URL(url || '/preview', 'http://synthetic.invalid').searchParams, units = query.has('volume'), ref = query.get('reference_version_id');
  if (query.get('format_profile') === 'baostock-daily-csv-v1') {
    const value = preview(raw);
    return {...value, format_profile: 'baostock-daily-csv-v1', status: 'BLOCKED', reference: null, timing: null,
      issues: [{code: 'BAOSTOCK_DIAGNOSTIC_ONLY', message: '未认证原件或用途，不能发布。'}],
      checks: {format: 'PASS', units: 'NOT_RUN', reference: 'NOT_RUN'},
      limits: {bytes: 65536, rows: 14, symbols: 2, symbols_per_exchange: 1, date_span_days: 7, cell_characters: 40},
      source_projection: {schema: 'baostock-csv-structure-v1', synthetic: raw.synthetic, provenance: raw.provenance,
        source_declaration: raw.source, license_declaration: raw.license, provider_verified: false,
        units: null, historical_available_at: null, timezone: null, request_parameters: null,
        request_parameters_verified: false, status_semantics_verified: false, calendar_coverage_verified: false,
        previous_close_verified: false, columns: ['date', 'code', 'open', 'high', 'low', 'close', 'volume', 'amount', 'adjustflag', 'tradestatus', 'isST'],
        rows: [{provider_symbol: 'sz.000002', symbol: 'SZ.000002', date: '2020-02-03', raw_fields: {date: '2020-02-03', code: 'sz.000002', open: '21.10', high: '22.00', low: '20.70', close: '21.30', volume: '321', amount: '6.83730e+3', adjustflag: '3', tradestatus: '1', isST: '0'}}],
        documented_field_contract: {scope: 'DEFINITIONS_ONLY_NOT_FILE_OR_HISTORICAL_FACT_AUTHENTICATION', volume_unit: 'shares', amount_unit: 'CNY', amount_table_decimal_places: 4}}};
  }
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
const baoProfile = 'baostock-daily-csv-v1';
const waitBao = h => h.wait(() => hasResult(h) && h.html().includes('BaoStock 字段检查通过'));
function fillBao(h) {
  fill(h, new File(['date,code,open,high,low,close,volume,amount,adjustflag,tradestatus,isST\n2020-02-03,sz.000002,21.10,22.00,20.70,21.30,321,6.83730e3,3,1,0'], 'self-authored.csv', {type: 'text/csv'}));
  h.change('预检文件格式', 'csv'); h.change('只读预检格式', baoProfile);
}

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
test('BaoStock explicit choice sends only profile and never enables publication', () => scene(async ({h, calls, used}) => {
  assert.equal(h.find(n => n.props['aria-label'] === '只读预检格式').props.value, 'project-daily-v1');
  fillBao(h); h.submit(); h.submit(); await waitBao(h);
  assert.equal(posts(calls).length, 1);
  assert.deepEqual([...new URL(calls.at(-1).url, 'http://synthetic.invalid').searchParams], [['format_profile', baoProfile]]);
  assert.ok(!h.html().includes('仅带入下方换算表单')); assert.equal(used.length, 0);
  for (const message of ['64 KiB、14 行、7 个自然日', '沪深各最多一证券', '不含 preclose/turn', '官方 K 线文档定义', '正式准入：BLOCKED', '原件完整性', '有效前向日 0']) assert.ok(h.html().includes(message), message);
  assert.ok(calls.every(c => c.url.startsWith('/api/v1/data/raw-files')));
}));
test('same original profile switch invalidates stale result and excludes old units', () => scene(async ({h, calls, used, originals, intercept}) => {
  fillBao(h); h.change('只读预检格式', 'project-daily-v1'); h.change('预检成交量单位', 'shares'); h.change('预检成交额单位', 'CNY'); h.change('预检价格单位', 'CNY_PER_SHARE'); h.submit();
  await h.wait(() => hasResult(h)); const original = [...originals.values()][0], staleUse = h.button('仅带入下方换算表单').props.onClick, waiting = [];
  intercept(call => call.method === 'GET' ? new Promise(resolve => waiting.push({call, resolve})) : undefined);
  h.submit(); await h.wait(() => waiting.length === 1);
  h.change('只读预检格式', baoProfile); assert.ok(!hasResult(h)); staleUse(); assert.equal(used.length, 0);
  h.submit(); await h.wait(() => waiting.length === 2);
  waiting[1].resolve(new Response(JSON.stringify(preview(original, waiting[1].call.url)), {status: 200})); await waitBao(h);
  waiting[0].resolve(new Response(JSON.stringify(preview(original, waiting[0].call.url)), {status: 200})); await new Promise(resolve => setImmediate(resolve));
  assert.ok(h.html().includes('BaoStock 字段检查通过')); assert.equal(posts(calls).length, 1);
  assert.ok(!waiting[1].call.url.includes('volume='));
  h.change('只读预检格式', 'project-daily-v1'); assert.ok(!hasResult(h));
}));
test('unknown upload freezes profile and configurations; retry retains original context', () => scene(async ({h, calls, intercept}) => {
  fillBao(h); let drop = true;
  intercept(call => {if (call.method === 'POST' && drop) {drop = false; throw Error('controlled response loss');}});
  h.submit(); await h.wait(() => h.html().includes('CONNECTION_ERROR'));
  assert.ok(h.find(n => n.props['aria-label'] === '只读预检格式').props.disabled);
  h.change('只读预检格式', 'project-daily-v1'); assert.equal(h.find(n => n.props['aria-label'] === '只读预检格式').props.value, baoProfile);
  h.submit(); await waitBao(h); assert.equal(posts(calls).length, 2);
  assert.equal(posts(calls)[0].body, posts(calls)[1].body); assert.equal(posts(calls)[0].headers['Idempotency-Key'], posts(calls)[1].headers['Idempotency-Key']);
}));
test('BaoStock GET failure retry and reselect reject delayed data for the previous original', () => scene(async ({h, calls, originals, intercept}) => {
  fillBao(h); h.submit(); await waitBao(h); const original = [...originals.values()][0], waiting = [];
  intercept(call => call.method === 'GET' ? new Promise(resolve => waiting.push({call, resolve})) : undefined);
  h.submit(); h.submit(); await h.wait(() => waiting.length === 2);
  waiting[1].resolve(new Response(JSON.stringify({error: {code: 'RAW_INTEGRITY', message: 'controlled'}}), {status: 409}));
  await h.wait(() => h.html().includes('RAW_INTEGRITY'));
  waiting[0].resolve(new Response(JSON.stringify(preview(original, waiting[0].call.url)), {status: 200})); await new Promise(resolve => setImmediate(resolve)); assert.ok(!hasResult(h));
  h.submit(); await h.wait(() => waiting.length === 3); h.button('另行选择原件').props.onClick();
  waiting[2].resolve(new Response(JSON.stringify(preview(original, waiting[2].call.url)), {status: 200})); await new Promise(resolve => setImmediate(resolve)); assert.ok(!hasResult(h));
  intercept(undefined); fillBao(h); h.submit(); await waitBao(h); assert.equal(posts(calls).length, 2);
}));
test('BaoStock rejects mismatched profile, origin, limits or admission flags', () => {
  const raw = stored({file_name: 'x.csv', format: 'csv', content_base64: 'eA==', source: 'self-authored', license: 'self-authored', synthetic: true});
  const url = '/preview?format_profile=' + baoProfile;
  assert.ok(view.validRawPreview(preview(raw, url), raw, baoProfile));
  for (const change of [x => x.format_profile = 'project-daily-v1', x => x.limits.rows = 128, x => x.limits.date_span_days = 366,
    x => x.status = 'CHECKS_PASSED', x => x.normalized_rows_sha256 = 'f'.repeat(64), x => x.source_projection.synthetic = false,
    x => x.source_projection.source_declaration = 'changed', x => x.source_projection.units = {volume: 'shares'}, x => x.source_projection.provider_verified = true,
    x => x.source_projection.rows = [null], x => delete x.source_projection.rows[0].raw_fields.code,
    x => x.source_projection.rows[0].raw_fields.volume = 321, x => x.source_projection.rows[0].raw_fields.amount = '1'.repeat(41),
    x => x.source_projection.rows[0].symbol = 'SH.000002', x => x.source_projection.rows[0].provider_symbol = 'sz.０００００２',
    x => x.source_projection.columns[0] = 'code']) {
    const result = preview(raw, url); change(result); assert.equal(view.validRawPreview(result, raw, baoProfile), false);
  }
});
test('BaoStock selection disables separate conversion form without discarding its state', () => {
  const h = hooks(oldView.RawData, {references, onCreated() {assert.fail('publication forbidden');}});
  try {
    h.find(n => n.type === view.RawPreview).props.onProfileChange(baoProfile);
    assert.ok(h.html().includes('下方换算发布已停用'));
    assert.ok(h.button('仅预检，不支持换算发布').props.disabled);
    h.find(n => n.type === view.RawPreview).props.onProfileChange('project-daily-v1');
    assert.ok(!h.html().includes('下方换算发布已停用'));
  } finally {h.close();}
});
test('optional actual API preview fixture obeys the same bound identities', {skip: !process.env.RAW_PREVIEW_FIXTURE}, () => {
  const fixture = JSON.parse(readFileSync(process.env.RAW_PREVIEW_FIXTURE, 'utf8')); assert.ok(fixture.raw);
  const keys = ['result', 'without_units', 'with_units', 'with_reference'].filter(k => fixture[k]); assert.ok(keys.length > 0);
  for (const key of keys) {const profile = fixture[key].format_profile || 'project-daily-v1'; assert.equal(view.validRawPreview(fixture[key], fixture.raw, profile), true, key); const html = renderToStaticMarkup(React.createElement(view.RawPreviewResult, {data: fixture[key], raw: fixture.raw, profile})); assert.ok(html.includes('未发布快照')); if (profile === baoProfile) assert.ok(html.includes('正式准入：BLOCKED'));}
});
test('actual API BaoStock response renders through handlers with the same retained request bytes', {skip: !process.env.RAW_PREVIEW_FIXTURE}, () => scene(async ({h, calls, intercept}) => {
  const fixture = JSON.parse(readFileSync(process.env.RAW_PREVIEW_FIXTURE, 'utf8'));
  if (fixture.result?.format_profile !== baoProfile) return; // Older generic integration fixtures remain supported.
  assert.equal(sha(Buffer.from(fixture.content_base64, 'base64')), fixture.raw.raw_sha256);
  intercept(call => {
    if (call.method === 'POST') {
      const body = JSON.parse(call.body); assert.equal(body.content_base64, fixture.content_base64);
      for (const key of ['file_name', 'format', 'source', 'license', 'synthetic']) assert.equal(body[key], fixture.raw[key]);
      return new Response(JSON.stringify(fixture.raw), {status: 201});
    }
    assert.equal(call.url, `/api/v1/data/raw-files/${fixture.raw.id}/preview?format_profile=${baoProfile}`);
    return new Response(JSON.stringify(fixture.result), {status: 200});
  });
  fill(h, new File([Buffer.from(fixture.content_base64, 'base64')], fixture.raw.file_name));
  h.change('预检文件格式', fixture.raw.format); h.change('预检来源声明', fixture.raw.source);
  h.change('预检授权说明', fixture.raw.license); h.change('预检数据性质', String(fixture.raw.synthetic));
  h.change('只读预检格式', baoProfile); h.submit(); h.submit(); await waitBao(h);
  assert.equal(posts(calls).length, 1); assert.ok(h.html().includes(fixture.raw.raw_sha256));
}));
console.log('raw preview transpile cache: ' + cache);
