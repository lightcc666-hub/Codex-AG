// Linux React SSR and hook tests only: no browser, Windows, SDK, account or database.
import test from 'node:test';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {mkdirSync, mkdtempSync, readFileSync, writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {resolve, join} from 'node:path';
import ts from 'typescript';
import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server';

const require = createRequire(import.meta.url);
const base = resolve(process.env.PAPER_WORKBENCH_CACHE || tmpdir());
assert.ok(base === '/tmp' || base.startsWith('/tmp/'), 'transpile output must stay in /tmp');
mkdirSync(base, {recursive: true});
const cache = mkdtempSync(join(base, 'paper-workbench-'));
writeFileSync(join(cache, 'package.json'), '{"type":"commonjs"}', {flag: 'wx'});
for (const [name, ext] of [['PaperWorkbench', 'tsx'], ['PaperStarter', 'tsx'], ['api', 'ts'], ['ui', 'tsx']]) {
  let output = ts.transpileModule(readFileSync(new URL(`../src/${name}.${ext}`, import.meta.url), 'utf8'), {compilerOptions: {
    jsx: ts.JsxEmit.ReactJSX, target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, esModuleInterop: true,
  }}).outputText;
  // Resolve existing dependencies without copying them or writing into node_modules.
  for (const dep of ['react', 'react/jsx-runtime', 'lucide-react']) output = output.replaceAll(`require("${dep}")`, `require(${JSON.stringify(require.resolve(dep))})`);
  writeFileSync(join(cache, `${name}.js`), output, {flag: 'wx'});
}
const view = require(join(cache, 'PaperWorkbench.js'));
const api = require(join(cache, 'api.js'));
const B = {real_runtime_enabled: false, effective_forward_days: 0, live_enabled: false, broker_calls: 0, execution_account_created: false};
const L = {...B, authorization_status: 'UNVERIFIED', material_authenticity: 'UNVERIFIED', is_admission_token: false, real_shadow_start: 'BLOCKED'};
const V = {synthetic: true, real_runtime_enabled: false, effective_forward_days: 0, live_enabled: false, broker_calls: 0};
const planId = 'synthetic-plan-one';
const row = (kind, content, id = kind.toLowerCase()) => ({id, kind, created_at: '2026-11-09T09:00:00+00:00', content: {plan_id: planId, ...content}});
function fixture() {
  const report = {status: 'COMPLETED', metrics: {final_nav_cny: '100123.45', net_pnl_cny: '123.45', total_fees_cny: '12.34'}, nav: [{date: '2026-11-09', cash_cny: '987.65', market_value_cny: '99135.80', nav_cny: '100123.45', valuation_status: 'CURRENT', positions: [{symbol: 'SH.600000', total_qty: 2300, sellable_qty: 2200, unsettled_qty: 100}]}], ledger: [{date: '2026-11-09', event_type: 'BUY', symbol: 'SH.600000', quantity_delta: 100, cash_delta_cny: '-1234.56', fee_components_cents: {commission: 500}}]};
  return {schema: 'paper-workbench-v1', checked_at: '2026-11-09T10:00:00+00:00', ...B,
    read_only: true, daily_checks_are_historical: true, results_are_synthetic_only: true,
    plan: row('PLAN', {...B, spec: {name: '明确合成准备', symbols: ['SH.600000', 'SZ.000001'], strategy: 'FIXED_EQUAL_WEIGHT_V1', signal_time: '18:00', execution: 'NEXT_SESSION_DAILY_CLOSE_ESTIMATE', initial_cash: '100000.00', planned_start_date: '2026-11-09', source_version_id: 'synthetic-source', warmup_dataset_id: 'synthetic-warmup', rules_id: 'synthetic-rules', cash_buffer: '.05', max_participation: '.1', slippage_bps: '10'}, bindings: {receipts_sha256: 'receipt-set-hash'}}, planId),
    preparation: {plan_id: planId, ...B, status: 'BLOCKED', material_binding_status: 'MATCHED', issues: [{code: 'MARKET_PERMISSION_UNVERIFIED', action: '请核实读取许可，无需券商执行账户'}]},
    daily_checks: [row('DAILY_CHECK', {...B, request: {business_date: '2026-11-09'}, material_checks: 'ENGINEERING_CHECKS_PASSED', issues: ['HISTORICAL_BACKFILL_NOT_FORWARD'], receipts: [{sequence: 0, received_at: '2026-11-09T09:01:00+00:00', raw_file_id: 'raw-test', raw_sha256: 'raw-hash', receipt_sha256: 'receipt-hash'}]})],
    checks: [row('CHECK', {...B, issues: [{code: 'MARKET_PERMISSION_UNVERIFIED'}]})],
    license_reviews: {...L, automatic_selection: false, items: [{...L, record: row('LICENSE_REVIEW', {}), withdrawal: null, current: {...L, document_state: 'READY_FOR_EXTERNAL_VERIFICATION', issues: []}}]},
    rehearsals: [row('REHEARSAL', {...B, report})],
    simulations: [{session: row('SESSION', {...V}, 'session-one'), day_count: 2, latest: row('DAY', {...V, session_id: 'session-one', business_date: '2026-11-09', report, reconciliation: {status: 'EXACT_CENTS_AND_SHARES'}})}]};
}
const html = data => renderToStaticMarkup(React.createElement(view.PaperWorkbenchResult, {data, planId: data?.plan?.id || planId}));
const clone = value => structuredClone(value);
function nodes(value) {return Array.isArray(value) ? value.flatMap(nodes) : React.isValidElement(value) ? [value, ...nodes(value.props.children)] : [];}
function words(value) {return Array.isArray(value) ? value.map(words).join('') : React.isValidElement(value) ? words(value.props.children) : typeof value === 'string' ? value : '';}
// A bounded event/effect harness; React SSR is used only after restoring real hooks.
function hooks(component, props = {}) {
  const slots = [], effects = []; let tree, closed = false;
  function draw() {
    let i = 0; const pending = [], saved = [React.useState, React.useEffect, React.useCallback];
    React.useState = initial => {const n = i++; if (!(n in slots)) slots[n] = typeof initial === 'function' ? initial() : initial; return [slots[n], next => {slots[n] = typeof next === 'function' ? next(slots[n]) : next;}];};
    React.useCallback = fn => {i++; return fn;};
    React.useEffect = (create, deps) => {const n = i++, old = effects[n]; if (!old || deps.some((v, j) => !Object.is(v, old.deps[j]))) pending.push(() => {old?.cleanup?.(); effects[n] = {deps, cleanup: create()};});};
    try {tree = component(props);} finally {[React.useState, React.useEffect, React.useCallback] = saved;}
    if (!closed) pending.forEach(fn => fn()); return tree;
  }
  return {draw, find: pred => nodes(draw()).find(pred), text: () => words(draw()),
    async settle() {await new Promise(resolve => setImmediate(resolve)); draw();},
    close() {closed = true; for (const effect of effects) effect?.cleanup?.();}};
}

test('Chinese summary exposes blockers, receipts and real field names in financial rows', () => {
  const data = fixture(); assert.equal(view.validPaperWorkbench(data, planId), true);
  const result = html(data);
  for (const s of ['仍被阻断', 'MARKET_PERMISSION_UNVERIFIED', '请核实读取许可', '待外部核实（非授权）', 'receipt-hash', 'raw-test', '987.65', '2300 / 2200 / 100', '12.34', 'commission：500', '有效前向观察 0 日', 'Windows 或浏览器中实测', '不是文件系统原子快照', '工程材料检查通过，非运行许可（ENGINEERING_CHECKS_PASSED）', '现金精确到分、股份逐项对账一致（EXACT_CENTS_AND_SHARES）', '估值时点有效（CURRENT）']) assert.ok(result.includes(s), s);
  assert.ok(!result.includes('<form')); assert.ok(!result.includes('运行</button>'));
  for (const s of ['持仓市值（元）', '99,135.80', '包含未卖出持仓估值', '卖出费用未扣', '不是可提现现金']) assert.ok(result.includes(s), s);
});
test('wrong response identity or open/missing top boundary never renders a result', () => {
  for (const mutate of [d => {d.plan.id = 'other';}, d => {d.schema = 'wrong';}, ...Object.keys(B).flatMap(key => [d => {d[key] = key === 'effective_forward_days' || key === 'broker_calls' ? 1 : true;}, d => {delete d[key];}]), d => {d.read_only = false;}, d => {d.daily_checks_are_historical = false;}, d => {d.results_are_synthetic_only = false;}]) {
    const data = fixture(); mutate(data);
    assert.equal(view.validPaperWorkbench(data, planId), false);
    const result = renderToStaticMarkup(React.createElement(view.PaperWorkbenchResult, {data, planId}));
    assert.ok(result.includes('已拒绝展示')); assert.ok(!result.includes('虚拟净值'));
  }
});
test('nested permission inflation, another plan/session, and malformed review data are rejected', () => {
  for (const mutate of [d => {d.preparation.status = 'READY';}, d => {d.preparation.plan_id = 'other';}, d => {d.preparation.issues = [];}, d => {d.checks[0].content.live_enabled = true;}, d => {d.daily_checks[0].content.plan_id = 'other';}, d => {d.rehearsals[0].content.broker_calls = 1;}, d => {d.license_reviews.automatic_selection = true;}, d => {d.license_reviews.items[0].current.authorization_status = 'VERIFIED';}, d => {d.license_reviews.items[0].current.issues = {};}, d => {d.simulations[0].session.content.synthetic = false;}, d => {d.simulations[0].latest.content.session_id = 'other';}, d => {d.simulations[0].latest.content.effective_forward_days = 2;}, d => {d.simulations[0].day_count = 0;}]) {
    const data = fixture(); mutate(data); assert.equal(view.validPaperWorkbench(data, planId), false); assert.ok(html(data).includes('已拒绝展示'));
  }
});
test('withdrawal and expiry remain visible even when historical engineering results passed', () => {
  for (const issue of ['REVIEW_WITHDRAWN', 'REVIEW_EXPIRED', 'SOURCE_WITHDRAWN']) {
    const data = fixture(); const review = data.license_reviews.items[0]; review.current.document_state = 'BLOCKED'; review.current.issues = [issue];
    if (issue === 'REVIEW_WITHDRAWN') review.withdrawal = row('LICENSE_REVIEW_WITHDRAWAL', {review_id: review.record.id}, 'withdrawn-review');
    const result = html(data); assert.ok(result.includes(issue)); assert.ok(result.includes('受阻（非授权）')); assert.ok(result.includes('每日工程检查历史')); assert.ok(result.includes('有效前向观察 0 日'));
  }
});
test('empty history and stale material cannot invent balances, permission or day credit', () => {
  const data = fixture(); data.daily_checks = []; data.checks = []; data.rehearsals = []; data.simulations = [];
  data.preparation.material_binding_status = 'BLOCKED';
  const result = html(data); for (const s of ['当前材料核验受阻', '尚无每日工程检查历史', '尚无合成演练记录', '尚无逐日合成虚拟账本']) assert.ok(result.includes(s));
  assert.ok(!result.includes('期末虚拟净值'));
  data.simulations = [{session: fixture().simulations[0].session, day_count: 0, latest: null}]; assert.ok(html(data).includes('不生成占位现金或持仓'));
});
test('malformed monetary reports and array items are rejected without filtering away evidence', () => {
  for (const key of ['rehearsal', 'latest']) {
    for (const mutate of [r => {r.metrics = null;}, r => {r.metrics.final_nav_cny = 100;}, r => {r.metrics.total_fees_cny = 'NaN';}, r => {delete r.metrics.net_pnl_cny;}, r => {r.nav = {};}, r => {r.nav.push(null);}, r => {r.nav[0].cash_cny = null;}, r => {delete r.nav[0].market_value_cny;}, r => {r.nav[0].positions.push('bad-row');}, r => {r.nav[0].positions[0].total_qty = 1.5;}, r => {r.nav[0].positions[0].sellable_qty = '100';}, r => {r.ledger = null;}, r => {r.ledger.push([]);}, r => {r.ledger[0].quantity_delta = 1.5;}, r => {r.ledger[0].cash_delta_cny = 'Infinity';}, r => {r.ledger[0].fee_components_cents.commission = '500';}]) {
      const data = fixture(), record = key === 'rehearsal' ? data.rehearsals[0] : data.simulations[0].latest;
      mutate(record.content.report); assert.equal(view.validPaperWorkbench(data, planId), false, key); assert.ok(html(data).includes('已拒绝展示')); assert.ok(!html(data).includes('期末虚拟净值'));
    }
    const data = fixture(), record = key === 'rehearsal' ? data.rehearsals[0] : data.simulations[0].latest;
    delete record.content.report; assert.equal(view.validPaperWorkbench(data, planId), false);
  }
  const data = fixture(); data.simulations[0].day_count = 11; assert.equal(view.validPaperWorkbench(data, planId), false);
});
test('documented first intent accepts empty nav with no fabricated pnl or holdings', () => {
  const data = fixture(); data.rehearsals = [];
  const report = data.simulations[0].latest.content.report;
  report.status = 'AWAIT_NEXT_SESSION'; report.nav = []; report.metrics = {initial_nav_cny: '100000.00', final_nav_cny: '100000.00', total_fees_cny: '0.00'};
  report.ledger = [{date: '2026-11-09', event_type: 'INITIAL_CASH', symbol: null, quantity_delta: 0, cash_delta_cny: '100000.00', fee_components_cents: {}}];
  data.simulations[0].day_count = 1;
  assert.equal(view.validPaperWorkbench(data, planId), true);
  const result = html(data); assert.ok(result.includes('首日仅意向，尚无成交盈亏')); assert.ok(result.includes('尚无逐日估值')); assert.ok(!result.includes('2300 / 2200 / 100'));
});
test('selector uses keyed details, leaves GET controls enabled, and removes absent plans', () => {
  const previous = api.useResource; const data = fixture(); let resource = {data: {items: [data.plan, {...clone(data.plan), id: 'plan-two'}], ...B}, loading: false, error: null, refresh() {}};
  api.useResource = path => {assert.equal(path, '/paper-forward-plans'); return resource;};
  const h = hooks(view.PaperWorkbench);
  try {
    h.find(n => n.type === 'select').props.onChange({target: {value: planId}});
    const first = h.find(n => typeof n.type === 'function' && n.type.name === 'PaperWorkbenchDetail'); assert.equal(first.key, `${planId}:0`);
    h.find(n => n.type === 'select').props.onChange({target: {value: 'plan-two'}});
    const second = h.find(n => n.type === first.type); assert.equal(second.key, 'plan-two:0'); assert.equal(second.props.planId, 'plan-two');
    resource = {...resource, loading: true}; assert.equal(h.find(n => n.type === first.type), undefined); assert.ok(!h.find(n => n.type === 'select').props.disabled);
    resource = {...resource, loading: false, error: Error('synthetic failure')}; assert.equal(h.find(n => n.type === first.type), undefined);
    resource = {...resource, data: {...B, items: []}, error: null}; assert.equal(h.find(n => n.type === first.type), undefined); assert.ok(h.text().includes('所选准备单不在当前列表'));
  } finally {h.close(); api.useResource = previous;}
});
function detailType() {
  const previous = api.useResource; api.useResource = () => ({data: {...B, items: [fixture().plan]}, loading: false, error: null, refresh() {}});
  const h = hooks(view.PaperWorkbench); try {h.find(n => n.type === 'select').props.onChange({target: {value: planId}}); return h.find(n => typeof n.type === 'function' && n.type.name === 'PaperWorkbenchDetail').type;} finally {h.close(); api.useResource = previous;}
}
test('detail loading and failure hide cached results, refresh never needs a mutation', () => {
  const Detail = detailType(), previous = api.useResource; let refreshes = 0; let resource = {data: fixture(), loading: false, error: null, refresh() {refreshes++;}};
  api.useResource = path => {assert.equal(path, `/paper-forward-plans/${planId}/workbench`); return resource;};
  const h = hooks(Detail, {planId});
  try {
    assert.ok(h.find(n => n.type === view.PaperWorkbenchResult));
    for (const state of [{loading: true, error: null}, {loading: false, error: Error('offline')}]) {
      resource = {...resource, ...state}; assert.equal(h.find(n => n.type === view.PaperWorkbenchResult), undefined);
      const button = h.find(n => n.type === 'button'); assert.ok(!button.props.disabled); button.props.onClick();
    }
    assert.equal(refreshes, 2);
  } finally {h.close(); api.useResource = previous;}
});
test('read failures expose only safe codes and hide raw messages, paths and prior details', () => {
  const Detail = detailType(), previous = api.useResource;
  try {
    for (const [code, expected] of [['PAPER_STORE_NOT_PREPARED', 'PAPER_STORE_NOT_PREPARED'], ['../../private/path', 'READ_FAILED']]) {
      api.useResource = () => ({data: fixture(), loading: false, error: Object.assign(Error('secret-token /private/account/path'), {code}), refresh() {}});
      const h = hooks(Detail, {planId});
      try {
        const tree = h.draw(); assert.equal(h.find(n => n.type === view.PaperWorkbenchResult), undefined);
        const result = renderToStaticMarkup(tree); assert.ok(result.includes(expected)); assert.ok(!result.includes('secret-token')); assert.ok(!result.includes('/private/')); assert.ok(!result.includes('虚拟净值'));
      } finally {h.close();}
    }
  } finally {api.useResource = previous;}
});
test('unmounted selection ignores late GET; latest refresh wins and failed refresh hides data', async () => {
  const Detail = detailType(), previous = [globalThis.fetch, globalThis.sessionStorage], pending = [], calls = [];
  globalThis.sessionStorage = {getItem() {return null;}, setItem() {}};
  globalThis.fetch = (url, options) => {assert.ok(url.startsWith('/api/v1/paper-forward-plans/')); assert.equal(options.method, 'GET'); calls.push({url, ...options}); return new Promise((resolve, reject) => pending.push({resolve: data => resolve(new Response(JSON.stringify(data), {status: 200})), reject}));};
  const first = hooks(Detail, {planId}), second = hooks(Detail, {planId: 'plan-two'});
  try {
    first.draw(); first.close(); second.draw();
    pending[0].resolve(fixture()); await second.settle(); assert.equal(second.find(n => n.type === view.PaperWorkbenchResult), undefined);
    const next = fixture(); next.plan.id = 'plan-two'; next.preparation.plan_id = 'plan-two';
    pending[1].resolve(next); await second.settle(); assert.equal(second.find(n => n.type === view.PaperWorkbenchResult).props.planId, 'plan-two');
    second.find(n => n.type === 'button').props.onClick(); second.draw(); assert.equal(second.find(n => n.type === view.PaperWorkbenchResult), undefined);
    second.find(n => n.type === 'button').props.onClick(); second.draw();
    pending[2].resolve(next); await second.settle(); assert.equal(second.find(n => n.type === view.PaperWorkbenchResult), undefined);
    pending[3].reject(Error('failed newest GET')); await second.settle(); assert.ok(second.find(n => typeof n.type === 'function' && n.type.name === 'ReadFailure')); assert.equal(second.find(n => n.type === view.PaperWorkbenchResult), undefined);
    assert.ok(calls.every(call => call.method === 'GET' && call.body === undefined));
  } finally {first.close(); second.close(); [globalThis.fetch, globalThis.sessionStorage] = previous;}
});
test('App adds the paper hash route while preserving the overview default', () => {
  const app = readFileSync(new URL('../src/App.tsx', import.meta.url), 'utf8');
  assert.ok(app.includes("{id:'paper-workbench',title:'纸面准备检查'")); assert.ok(app.includes("route.page === 'paper-workbench' && <PaperWorkbench/>")); assert.ok(app.includes("? page : 'overview'"));
});
test('optional actual API sequence is rendered without assuming fixed IDs or names', {skip: !process.env.PAPER_WORKBENCH_FIXTURE}, () => {
  const sequence = JSON.parse(readFileSync(process.env.PAPER_WORKBENCH_FIXTURE, 'utf8'));
  for (const key of ['ready', 'withdrawn', 'expired', 'source_withdrawn']) {
    assert.ok(sequence[key]?.plan?.id, `missing ${key}.plan.id`);
    assert.equal(view.validPaperWorkbench(sequence[key], sequence[key].plan.id), true, `${key}: actual API contract`);
    const result = html(sequence[key]); assert.ok(result.includes('仍被阻断')); assert.ok(result.includes('有效前向观察 0 日')); assert.ok(!result.includes('已拒绝展示'));
  }
  assert.ok(html(sequence.ready).includes('待外部核实（非授权）'));
  for (const [key, issue] of [['withdrawn', 'REVIEW_WITHDRAWN'], ['expired', 'REVIEW_EXPIRED'], ['source_withdrawn', 'SOURCE_WITHDRAWN']]) assert.ok(html(sequence[key]).includes(issue), `${key}: ${issue}`);
});
console.log(`paper workbench transpile cache: ${cache}`);
