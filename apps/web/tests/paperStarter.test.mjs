import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {api, view, workbench, hooks, storage, fixture, cache} from './paperStarterHarness.mjs';

let identityCount = 0;
async function scene(run, customize = () => {}) {
  const old = [globalThis.fetch, globalThis.sessionStorage], data = fixture(), calls = [], changed = [];
  globalThis.sessionStorage = storage(); sessionStorage.setItem(api.TOKEN_KEY, 'synthetic-owner-' + ++identityCount);
  // Match production defaults initially; all requests remain inside this fake fetch.
  data.preview.config.name = '首次合成纸面准备'; data.registered.plan.content.spec.name = data.preview.config.name; data.registered.starter.content.config.name = data.preview.config.name;
  customize(data);
  let intercept;
  globalThis.fetch = async (url, options) => {
    assert.ok(url.startsWith('/api/v1/')); const call = {url, ...options}; calls.push(call);
    if (intercept) {const response = await intercept(call); if (response !== undefined) return response;}
    const result = options.method === 'GET' ? data.status : url.endsWith('/preview') ? data.preview : url.endsWith('/register') ? data.registered : data.result;
    return new Response(JSON.stringify(result), {status: 200});
  };
  const h = hooks(view.PaperStarterForm, {onChanged: id => changed.push(id)});
  try {await h.wait(() => h.html().includes('后端独立核验')); await run({h, data, calls, changed, intercept: fn => {intercept = fn;}});} finally {h.close(); [globalThis.fetch, globalThis.sessionStorage] = old;}
}
async function preview(h) {h.preview(); await h.wait(() => h.html().includes('合成预览：尚未登记'));}
async function register(h) {h.consent('确认仅登记合成准备'); h.button('明确登记合成准备').props.onClick(); await h.wait(() => h.html().includes('合成准备单已登记') && !h.find(n => n.props['aria-label'] === '确认运行历史合成演练').props.disabled);}
const posts = calls => calls.filter(c => c.method === 'POST');

test('explicit preview, registration and separately consented rehearsal preserve the synthetic boundary', () => scene(async ({h, calls, changed}) => {
  assert.equal(posts(calls).length, 0); await preview(h); assert.equal(posts(calls).length, 1);
  assert.ok(h.button('明确登记合成准备').props.disabled); assert.equal(changed.length, 0);
  for (const s of ['不超过 100 万元', '0.05 表示保留 5%', '0.01 表示最多使用', '1 bps = 0.01%', '买入佣金率', '卖出印花税率', '不是当前券商费率']) assert.ok(h.html().includes(s), s);
  assert.equal(h.find(n => n.props.name === 'name').props.maxLength, 80); assert.equal(h.find(n => n.props.name === 'initial_cash').props.maxLength, 32);
  const before = calls.length; h.button('取消本次准备').props.onClick(); assert.equal(calls.length, before); assert.ok(!h.html().includes('合成预览：尚未登记'));
  await preview(h); await register(h); assert.equal(posts(calls).length, 3); assert.equal(changed.length, 1);
  assert.ok(h.button('运行一次历史合成演练').props.disabled);
  h.consent('确认运行历史合成演练'); const click = h.button('运行一次历史合成演练').props.onClick; click(); click();
  await h.wait(() => h.html().includes('历史合成演练已保存'));
  assert.equal(posts(calls).length, 4); assert.equal(changed.length, 2); assert.equal(changed[0], changed[1]);
  assert.deepEqual(JSON.parse(posts(calls).at(-1).body), fixture().result.content.request);
  for (const s of ['合成假设', '实际接收发生在当前', '历史可用时间为夹具虚构', '真实观察 0 日', '真实订单 0', 'Windows 及浏览器未实测', '失败可能保留']) assert.ok(h.html().includes(s), s);
}));
test('edited input invalidates preview and consent; stale register handlers cannot submit', () => scene(async ({h, calls}) => {
  await preview(h); h.consent('确认仅登记合成准备'); const stale = h.button('明确登记合成准备').props.onClick;
  h.find(n => n.props.name === 'initial_cash').props.onChange({target: {value: '12000.00'}}); stale(); await new Promise(resolve => setImmediate(resolve));
  assert.equal(posts(calls).length, 1); assert.ok(!h.html().includes('合成预览：尚未登记'));
}));
test('double clicks issue one registration and unknown response reuses identity, body and key', () => scene(async ({h, calls, changed, data, intercept}) => {
  await preview(h); let lost = true;
  intercept(async call => {if (call.url.endsWith('/register') && lost) {lost = false; throw Error('secret path/token never render');}});
  h.consent('确认仅登记合成准备'); const click = h.button('明确登记合成准备').props.onClick; click(); click();
  await h.wait(() => h.html().includes('CONNECTION_ERROR')); assert.equal(posts(calls).length, 2); assert.equal(changed.length, 0);
  assert.ok(h.find(n => n.props.name === 'initial_cash').props.disabled); assert.ok(!h.html().includes('secret path/token'));
  h.button('以原身份确认原请求').props.onClick(); await h.wait(() => h.html().includes('合成准备单已登记'));
  const writes = posts(calls).filter(c => c.url.endsWith('/register')); assert.equal(writes.length, 2); assert.equal(writes[0].body, writes[1].body); assert.deepEqual(writes[0].headers, writes[1].headers);
  assert.equal(changed[0], data.registered.plan.id);
}));
test('identity change clears consent and rejects old confirmation without transmitting a write', () => scene(async ({h, calls}) => {
  await preview(h); h.consent('确认仅登记合成准备'); const click = h.button('明确登记合成准备').props.onClick;
  sessionStorage.setItem(api.TOKEN_KEY, 'synthetic-other-owner'); click(); await new Promise(resolve => setImmediate(resolve));
  assert.equal(posts(calls).length, 1); assert.ok(h.html().includes('IDENTITY_CHANGED_CONSENT_CLEARED')); assert.ok(!h.html().includes('合成预览：尚未登记'));
}));
test('STOP permits preview but denies registration and existing rehearsal; nonowner cannot preview', async () => {
  await scene(async ({h, calls}) => {await preview(h); assert.ok(h.button('明确登记合成准备').props.disabled); assert.equal(posts(calls).length, 1);}, d => {d.status.stopped = true;});
  const old = [globalThis.fetch, globalThis.sessionStorage], data = fixture(); globalThis.sessionStorage = storage(); sessionStorage.setItem(api.TOKEN_KEY, 'synthetic-viewer'); data.status.role = 'viewer';
  globalThis.fetch = async () => new Response(JSON.stringify(data.status), {status: 200}); const h = hooks(view.PaperStarterForm, {onChanged() {assert.fail('nonowner write');}});
  try {await h.wait(() => h.html().includes('非 owner')); assert.ok(h.button('预览合成准备').props.disabled); h.preview(); await new Promise(resolve => setImmediate(resolve));} finally {h.close(); [globalThis.fetch, globalThis.sessionStorage] = old;}
});
test('selecting an existing registration is read-only and still needs independent rehearsal consent', () => scene(async ({h, calls, changed, data}) => {
  h.find(n => n.props['aria-label'] === '已有合成登记').props.onChange({target: {value: data.registered.starter.id}});
  assert.equal(posts(calls).length, 0); assert.equal(changed[0], data.registered.plan.id); assert.ok(h.button('运行一次历史合成演练').props.disabled);
}, d => {d.status.items = [d.registered];}));
test('bad preview is unknown, never displayed as success, and original response can be confirmed', () => scene(async ({h, calls, data, intercept}) => {
  let invalid = true; intercept(async call => {if (call.url.endsWith('/preview') && invalid) return new Response(JSON.stringify({...data.preview, broker_calls: 1}), {status: 200});});
  h.preview(); await h.wait(() => h.html().includes('RESPONSE_OUTCOME_UNKNOWN')); assert.ok(!h.html().includes('合成预览：尚未登记'));
  invalid = false; h.button('以原身份确认原请求').props.onClick(); await h.wait(() => h.html().includes('合成预览：尚未登记'));
  const writes = posts(calls); assert.equal(writes[0].headers['Idempotency-Key'], writes[1].headers['Idempotency-Key']);
}));
test('unknown registration cannot transfer identity and STOP prevents original confirmation', () => scene(async ({h, calls, changed, data, intercept}) => {
  await preview(h); let unavailable = true;
  intercept(async call => {if (call.url.endsWith('/register') && unavailable) return new Response(JSON.stringify({detail: {code: 'IDEMPOTENCY_OUTCOME_UNKNOWN', message: 'do not display secret/path'}}), {status: 500});});
  h.consent('确认仅登记合成准备'); h.button('明确登记合成准备').props.onClick(); await h.wait(() => h.html().includes('IDEMPOTENCY_OUTCOME_UNKNOWN'));
  const original = sessionStorage.getItem(api.TOKEN_KEY), writes = posts(calls).length;
  sessionStorage.setItem(api.TOKEN_KEY, 'synthetic-other-identity'); h.button('以原身份确认原请求').props.onClick(); await h.wait(() => h.html().includes('IDENTITY_CHANGED_CONSENT_CLEARED'));
  assert.equal(posts(calls).length, writes); assert.equal(changed.length, 0);
  sessionStorage.setItem(api.TOKEN_KEY, original); h.button('以原身份确认原请求').props.onClick();
  await h.wait(() => !h.button('以原身份确认原请求').props.disabled);
  data.status.stopped = true; h.button('刷新合成准备状态').props.onClick(); await h.wait(() => h.html().includes('运行已停止'));
  assert.ok(h.button('以原身份确认原请求').props.disabled); h.button('以原身份确认原请求').props.onClick(); assert.equal(posts(calls).length, writes);
  data.status.stopped = false; h.button('刷新合成准备状态').props.onClick(); await h.wait(() => !h.button('以原身份确认原请求').props.disabled);
  h.button('以原身份确认原请求').props.onClick(); await h.wait(() => posts(calls).length === writes + 1 && h.html().includes('IDEMPOTENCY_OUTCOME_UNKNOWN'));
  unavailable = false; h.button('以原身份确认原请求').props.onClick(); await h.wait(() => h.html().includes('合成准备单已登记'));
  const attempts = posts(calls).filter(c => c.url.endsWith('/register')); assert.equal(attempts.length, 3);
  assert.ok(attempts.every(c => c.body === attempts[0].body && c.headers['Idempotency-Key'] === attempts[0].headers['Idempotency-Key'] && c.headers.Authorization === attempts[0].headers.Authorization));
  assert.ok(!h.html().includes('do not display secret/path'));
}));
test('unmounted form does not display a late preview or run subsequent writes', () => scene(async ({h, calls, data, changed, intercept}) => {
  let resolve;
  intercept(call => call.url.endsWith('/preview') ? new Promise(r => {resolve = r;}) : undefined);
  h.preview(); await h.wait(() => typeof resolve === 'function'); h.close();
  resolve(new Response(JSON.stringify(data.preview), {status: 200})); await new Promise(r => setImmediate(r));
  assert.equal(changed.length, 0); assert.equal(posts(calls).length, 1); assert.ok(!h.html().includes('合成预览：尚未登记'));
}));
test('response validators reject swapped registrations and inflated flags', () => {
  for (const mutate of [d => {d.registered.starter.content.plan_id = 'other';}, d => {d.registered.starter.content.check_id = 'other';}, d => {d.registered.plan.content.spec.initial_cash = '2.00';}, d => {d.registered.check.content.status = 'READY';}, d => {d.registered.broker_calls = 1;}, d => {d.registered.starter.content.synthetic = false;}]) {
    const d = fixture(); mutate(d); assert.equal(view.validStarterRegistration(d.registered), false);
    const result = renderToStaticMarkup(React.createElement(view.PaperStarterResult, {registration: d.registered})); assert.ok(result.includes('拒绝显示成功'));
  }
  const d = fixture(); assert.equal(view.validStarterPreview({...d.preview, summary: {...d.preview.summary, synthetic: false}}), false);
  assert.equal(view.validStarterPreview({...d.preview, synthetic: false}), false);
  for (const invalid of ['', 'NaN', '-1', '0']) assert.equal(view.validStarterPreview({...d.preview, config: {...d.preview.config, initial_cash: invalid}}), false);
  const wrongReport = fixture(); wrongReport.result.content.report.ledger = [null];
  assert.ok(renderToStaticMarkup(React.createElement(view.PaperStarterResult, {registration: wrongReport.registered, result: wrongReport.result})).includes('拒绝显示成功'));
});
test('optional actual API fixture retains synthetic registration and workbench boundaries', {skip: !process.env.PAPER_STARTER_FIXTURE}, () => {
  const d = JSON.parse(readFileSync(process.env.PAPER_STARTER_FIXTURE, 'utf8'));
  for (const key of ['preview', 'registered', 'result', 'workbench', 'status']) assert.ok(d[key], key);
  assert.equal(view.validStarterPreview(d.preview), true); assert.equal(view.validStarterRegistration(d.registered, d.preview), true); assert.equal(view.validStarterStatus(d.status), true);
  const html = renderToStaticMarkup(React.createElement(view.PaperStarterResult, {registration: d.registered, result: d.result})); assert.ok(html.includes('历史合成演练已保存')); assert.ok(!html.includes('拒绝显示成功'));
  assert.equal(workbench.validPaperWorkbench(d.workbench, d.registered.plan.id), true);
});
console.log('paper starter transpile cache: ' + cache);
