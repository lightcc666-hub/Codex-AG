// Real React handlers -> stdin/stdout TestClient transport. No SDK or external API.
import {createInterface} from 'node:readline';
import {writeFileSync} from 'node:fs';
import assert from 'node:assert/strict';
import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {api, view, workbench, hooks, storage} from './paperStarterHarness.mjs';
const iterator = createInterface({input: process.stdin})[Symbol.asyncIterator]();
const initial = JSON.parse((await iterator.next()).value), pending = new Map(), calls = [];
let sequence = 0, stage = 'status', page;
globalThis.sessionStorage = storage(); sessionStorage.setItem(api.TOKEN_KEY, initial.token);
globalThis.fetch = (url, options) => new Promise((resolve, reject) => {
  const seq = ++sequence; pending.set(seq, {resolve, reject}); calls.push({url, ...options});
  // Headers are transport data for TestClient only. Never include them in results/logs.
  process.stdout.write(JSON.stringify({seq, url, method: options.method, headers: options.headers, body: options.body}) + '\n');
});
void (async () => {for await (const line of iterator) {const reply = JSON.parse(line), item = pending.get(reply.seq); if (!item) continue; pending.delete(reply.seq); if (reply.drop || reply.lost) item.reject(Error('controlled lost response')); else item.resolve(new Response(JSON.stringify(reply.body), {status: reply.status, headers: {'Content-Type': 'application/json'}}));}})();
try {
  assert.ok(['normal', 'register_lost'].includes(initial.scenario));
  const changed = []; let lastChanged = Promise.resolve(), summaryData;
  page = hooks(view.PaperStarterForm, {onChanged: id => {changed.push(id); lastChanged = (async () => {await api.api('/paper-forward-plans'); summaryData = await api.api(`/paper-forward-plans/${encodeURIComponent(id)}/workbench`);})();}}, 30000);
  await page.wait(() => page.html().includes('后端独立核验'));
  if (initial.name) page.find(n => n.props.name === 'name').props.onChange({target: {value: initial.name}});
  stage = 'preview-cancel'; page.preview(); await page.wait(() => page.html().includes('合成预览：尚未登记'));
  const count = sequence; page.button('取消本次准备').props.onClick(); assert.equal(sequence, count);
  assert.ok(!page.html().includes('合成预览：尚未登记'));
  stage = 'preview-register'; page.preview(); await page.wait(() => page.html().includes('合成预览：尚未登记'));
  assert.ok(page.button('明确登记合成准备').props.disabled);
  page.consent('确认仅登记合成准备'); const register = page.button('明确登记合成准备').props.onClick; register(); register();
  if (initial.scenario === 'register_lost') {stage = 'same-key-confirmation'; await page.wait(() => page.html().includes('CONNECTION_ERROR')); page.button('以原身份确认原请求').props.onClick();}
  await page.wait(() => page.html().includes('合成准备单已登记') && !page.find(n => n.props['aria-label'] === '确认运行历史合成演练').props.disabled);
  await lastChanged; assert.equal(changed.length, 1); assert.ok(workbench.validPaperWorkbench(summaryData, changed[0])); assert.equal(summaryData.rehearsals.length, 0);
  const writes = calls.filter(c => c.method === 'POST' && c.url.endsWith('/register'));
  assert.equal(writes.length, initial.scenario === 'register_lost' ? 2 : 1);
  if (writes.length === 2) {assert.ok(writes[0].body === writes[1].body); assert.ok(writes[0].headers.Authorization === writes[1].headers.Authorization); assert.ok(writes[0].headers['Idempotency-Key'] === writes[1].headers['Idempotency-Key']);}
  stage = 'separate-rehearsal-consent'; assert.ok(page.button('运行一次历史合成演练').props.disabled);
  page.consent('确认运行历史合成演练'); const rehearse = page.button('运行一次历史合成演练').props.onClick; rehearse(); rehearse();
  await page.wait(() => page.html().includes('历史合成演练已保存')); await lastChanged;
  assert.equal(changed.length, 2); assert.equal(changed[0], changed[1]); assert.equal(calls.filter(c => c.method === 'POST' && c.url.endsWith('/rehearsals')).length, 1);
  assert.ok(workbench.validPaperWorkbench(summaryData, changed[1])); assert.equal(summaryData.rehearsals.length, 1);
  assert.equal(summaryData.effective_forward_days, 0); assert.equal(summaryData.broker_calls, 0); assert.equal(summaryData.live_enabled, false);
  stage = 'final-render'; const html = page.html() + renderToStaticMarkup(React.createElement(workbench.PaperWorkbenchResult, {data: summaryData, planId: changed[1]}));
  assert.ok(!html.includes(initial.token)); assert.ok(html.includes('合成演练')); assert.ok(html.includes('持仓市值'));
  if (initial.html) writeFileSync(initial.html, html, {flag: 'wx'});
  page.close(); process.stdout.write(JSON.stringify({done: true, scenario: initial.scenario, plan_id: changed[1], summary: {callbacks: changed.length, registration_posts: writes.length, rehearsal_posts: 1, real_days: 0, broker_calls: 0, browser_tested: false}}) + '\n'); process.exit(0);
} catch (error) {
  page?.close(); process.stderr.write(JSON.stringify({error: 'PAPER_STARTER_BRIDGE_FAILED', stage, type: error instanceof Error ? error.name : 'UnknownError'}) + '\n'); process.exit(1);
}
