// React hooks/SSR only, no browser or SDK. All generated files stay in /tmp.
import {createRequire} from 'node:module';
import {mkdirSync, mkdtempSync, readFileSync, writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {resolve, join} from 'node:path';
import assert from 'node:assert/strict';
import ts from 'typescript';
import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
const require = createRequire(import.meta.url), base = resolve(process.env.PAPER_STARTER_CACHE || tmpdir());
assert.ok(base === '/tmp' || base.startsWith('/tmp/'));
mkdirSync(base, {recursive: true});
export const cache = mkdtempSync(join(base, 'paper-starter-'));
writeFileSync(join(cache, 'package.json'), '{"type":"commonjs"}', {flag: 'wx'});
for (const [name, ext] of [['PaperStarter', 'tsx'], ['PaperWorkbench', 'tsx'], ['api', 'ts'], ['ui', 'tsx']]) {
  let output = ts.transpileModule(readFileSync(new URL(`../src/${name}.${ext}`, import.meta.url), 'utf8'), {compilerOptions: {jsx: ts.JsxEmit.ReactJSX, target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, esModuleInterop: true}}).outputText;
  for (const dep of ['react', 'react/jsx-runtime', 'lucide-react']) output = output.replaceAll(`require("${dep}")`, `require(${JSON.stringify(require.resolve(dep))})`);
  writeFileSync(join(cache, name + '.js'), output, {flag: 'wx'});
}
export const api = require(join(cache, 'api.js')), view = require(join(cache, 'PaperStarter.js')), workbench = require(join(cache, 'PaperWorkbench.js'));
export function storage() {const values = new Map(); return {getItem: k => values.get(k) ?? null, setItem: (k, v) => values.set(k, String(v)), removeItem: k => values.delete(k)};}
export function nodes(value) {return Array.isArray(value) ? value.flatMap(nodes) : React.isValidElement(value) ? [value, ...nodes(value.props.children)] : [];}
export function text(value) {return Array.isArray(value) ? value.map(text).join('') : React.isValidElement(value) ? text(value.props.children) : typeof value === 'string' ? value : '';}
export function hooks(component, props = {}, timeout = 1500) {
  const slots = [], effects = []; let tree, closed = false;
  function draw() {
    let i = 0; const pending = [], saved = [React.useState, React.useEffect, React.useRef, React.useCallback];
    React.useState = initial => {const n = i++; if (!(n in slots)) slots[n] = typeof initial === 'function' ? initial() : initial; return [slots[n], next => {slots[n] = typeof next === 'function' ? next(slots[n]) : next;}];};
    React.useRef = initial => {const n = i++; if (!(n in slots)) slots[n] = {current: initial}; return slots[n];};
    React.useCallback = fn => {i++; return fn;};
    React.useEffect = (create, deps) => {const n = i++, old = effects[n]; if (!old || deps.some((v, j) => !Object.is(v, old.deps[j]))) pending.push(() => {old?.cleanup?.(); effects[n] = {deps, cleanup: create()};});};
    try {tree = component(props);} finally {[React.useState, React.useEffect, React.useRef, React.useCallback] = saved;}
    if (!closed) pending.forEach(fn => fn()); return tree;
  }
  function find(pred) {const result = nodes(draw()).find(pred); assert.ok(result, 'missing UI node: ' + String(pred)); return result;}
  return {draw, find, button: label => find(n => n.type === 'button' && text(n).includes(label)), html: () => renderToStaticMarkup(draw()),
    preview() {find(n => n.type === 'form').props.onSubmit({preventDefault() {}});},
    consent(label) {const node = find(n => n.props['aria-label'] === label); assert.ok(!node.props.disabled); node.props.onChange({target: {checked: true}});},
    async wait(predicate) {const until = Date.now() + timeout; while (Date.now() < until) {draw(); if (predicate()) return; await new Promise(resolve => setTimeout(resolve, 2));} throw Error('bounded UI wait expired');},
    close() {closed = true; for (const effect of effects) effect?.cleanup?.();}};
}

export const B = {real_runtime_enabled: false, effective_forward_days: 0, live_enabled: false, broker_calls: 0, execution_account_created: false};
export const config = {name: '合成测试准备', initial_cash: '10010.00', cash_buffer: '0', max_participation: '1', slippage_bps: '0'};
export const request = {assertion: 'SELF_AUTHORED_SYNTHETIC_REHEARSAL_ONLY', signal_date: '2025-01-02', end_date: '2025-01-06'};
export function fixture() {
  const preview = {schema: 'paper-synthetic-starter-preview-v1', config: {...config}, preview_sha256: 'a'.repeat(64), summary: {symbols: ['SH.600000', 'SZ.000001'], warmup_start: '2025-01-02', warmup_end: '2025-01-06', planned_start_date: '2025-01-07', row_count: 6, synthetic: true, initial_cash: config.initial_cash, strategy: 'FIXED_EQUAL_WEIGHT_V1'}, rehearsal_request: {...request}, rules: {provenance: 'SYNTHETIC_ASSUMPTION', rules: [{commission_rate_buy: '0.0003', commission_rate_sell: '0.0003', min_commission_cny_buy: '5.00', min_commission_cny_sell: '5.00', stamp_rate_sell: '0.0005', transfer_rate_buy: '0.00001', transfer_rate_sell: '0.00001'}]}, notes: ['自制合成费用'], synthetic: true, ...B};
  const plan = {id: 'pp_plan_synthetic', kind: 'PLAN', content: {...B, spec: {...config, ...preview.summary, signal_time: '18:00', execution: 'NEXT_SESSION_DAILY_CLOSE_ESTIMATE'}}};
  const check = {id: 'pp_check_synthetic', kind: 'CHECK', content: {...B, plan_id: plan.id, status: 'BLOCKED'}};
  const starter = {id: 'pp_starter_synthetic', kind: 'STARTER', content: {...B, synthetic: true, plan_id: plan.id, check_id: check.id, preview_sha256: preview.preview_sha256, config: {...config}, rehearsal_request: {...request}}};
  const registered = {schema: 'paper-synthetic-starter-registration-v1', starter, plan, check, rehearsal_request: {...request}, already_registered: false, synthetic: true, ...B};
  const result = {id: 'pp_rehearsal_synthetic', kind: 'REHEARSAL', content: {...B, plan_id: plan.id, status: 'COMPLETED_SYNTHETIC_REHEARSAL', request: {...request}, report: {metrics: {final_nav_cny: '10010.00', net_pnl_cny: '0.00', total_fees_cny: '0.00'}, nav: [], ledger: []}}};
  const status = {schema: 'paper-synthetic-starter-status-v1', role: 'owner', stopped: false, items: [], synthetic: true, ...B};
  return {preview, registered, result, status};
}
