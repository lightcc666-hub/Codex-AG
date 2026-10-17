// Parent owns servers, capacity gates and final frozen identity. Never launches services.
import fs from 'node:fs';
import path from 'node:path';
import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import {chromium, expect} from '@playwright/test';
const base = process.env.ASHARE_BROWSER_URL, out = process.env.ASHARE_EVIDENCE_DIR, runtime = process.env.ASHARE_BROWSER_VAR;
if (!base || !out || !runtime) throw Error('Parent-managed browser URL, evidence directory and runtime required');
const token = JSON.parse(fs.readFileSync(path.join(runtime, 'auth_tokens.json'))).owner;
const browser = await chromium.launch({headless: true, executablePath: process.env.CHROMIUM_PATH || '/usr/bin/chromium', args: ['--no-sandbox']});
const page = await browser.newPage({viewport: {width: 1600, height: 1100}, locale: 'zh-CN'});
const errors = [], responses = [];
page.on('pageerror', e => errors.push(e.message));
const save = (name, value) => fs.writeFileSync(path.join(out, name), JSON.stringify(value, null, 2), {flag: 'wx'});
async function post(label, suffix, expectedStatus) {
  const next = page.waitForResponse(r => r.request().method() === 'POST' && r.url().endsWith(suffix));
  await page.getByRole('button', {name: label, exact: true}).click();
  const response = await next, value = await response.json();
  const item = {label, suffix, status: response.status(), value}; responses.push(item); save(`cont50-ui-response-${responses.length}.json`, item);
  if (expectedStatus) assert.equal(response.status(), expectedStatus, JSON.stringify(value)); else assert.ok(response.ok(), JSON.stringify(value));
  return value;
}
async function refreshRun(id) {
  const next = page.waitForResponse(r => r.request().method() === 'GET' && r.url().endsWith('/data/paged-runs/' + id));
  await page.getByRole('button', {name: '重新读取运行与收据', exact: true}).click();
  const response = await next; assert.ok(response.ok()); return response.json();
}
try {
  await page.goto(base); await page.getByPlaceholder('粘贴本地访问令牌').fill(token); await page.getByRole('button', {name: '连接工作台', exact: true}).click();
  await page.getByRole('link', {name: '数据中心', exact: true}).click();
  await page.locator('summary').filter({hasText: /^登记来源与文件计划$/}).click();
  await post('创建合成参考与三页示例', '/data/reference-versions');
  await expect(page.getByLabel('分页来源标识', {exact: true})).not.toHaveValue('');
  const source = await post('登记不可变分页来源', '/data/source-versions');
  assert.equal(source.qualification, 'UNKNOWN'); assert.equal(source.provider_verified, false);
  await expect(page.getByLabel('运行使用的分页来源', {exact: true})).toHaveValue(source.id);
  const run = await post('冻结计划并创建运行', '/data/paged-runs');
  assert.equal(run.next_sequence, 0); assert.equal(run.spec.pages.length, 3);
  assert.equal(run.spec.run_kind, 'INITIAL'); assert.equal(run.accepted_rows, 0);
  await expect(page.getByRole('button', {name: '提交下一页原文件', exact: true})).toBeEnabled();
  await post('提交下一页原文件', '/data/paged-runs/' + run.id + '/pages/0');
  await expect(page.getByText('已确认 1 / 3 页 · 10 行', {exact: true})).toBeVisible();
  // Reach WAITING through the real owner UI, then explicitly continue the same run.
  // Reload the browser after pausing; process restart remains a separate backend test.
  const beforePause = await refreshRun(run.id);
  assert.equal(beforePause.status, 'RECEIVING');
  assert.equal(beforePause.next_sequence, 1); assert.equal(beforePause.accepted_rows, 10);
  assert.equal(beforePause.processing_attempts, 1); assert.equal(beforePause.receipts.length, 1);
  const progressKeys = ['spec', 'request_hash', 'plan_sha256', 'source_sha256', 'source_event_id', 'parent_sha256', 'converter_sha256', 'next_sequence', 'confirmed_cursor', 'accepted_rows', 'accepted_bytes', 'processing_attempts', 'receipts', 'attempts', 'publication_intent'];
  const preservedProgress = item => Object.fromEntries(progressKeys.map(key => [key, item[key]]));
  const governanceToggle = page.locator('summary').filter({hasText: /^取消、显式续作与来源治理$/});
  await governanceToggle.click();
  await page.getByLabel('分页治理理由', {exact: true}).fill('合成验收：第1页确认后主动暂停，保留原计划、收据与处理预算');
  // Preserve explicit synthetic originals before reload. Every byte digest must match
  // the browser-frozen plan; regeneration is never accepted on a name-only match.
  const fixtureDays = [];
  for (let date = new Date('2025-01-02T00:00:00Z'); fixtureDays.length < 30; date.setUTCDate(date.getUTCDate() + 1)) {
    if (date.getUTCDay() !== 0 && date.getUTCDay() !== 6) fixtureDays.push(date.toISOString().slice(0, 10));
  }
  const fixtureRows = fixtureDays.map((date, i) => ({symbol: 'SH.600000', date, open: (10 + i / 100).toFixed(2), high: (10.3 + i / 100).toFixed(2), low: (9.9 + i / 100).toFixed(2), close: (10.2 + i / 100).toFixed(2), volume: 10000, amount: (102000 + i * 100).toFixed(2), available_at: date + 'T15:01:00+08:00', revision: 1}));
  const recoveryFiles = [0, 1, 2].map(sequence => {
    const bytes = Buffer.from(JSON.stringify(fixtureRows.slice(sequence * 10, sequence * 10 + 10)));
    assert.equal(crypto.createHash('sha256').update(bytes).digest('hex'), run.spec.pages[sequence].raw_sha256);
    const filename = path.join(out, 'cont50-ui-reload-original-page-' + sequence + '.json');
    fs.writeFileSync(filename, bytes, {flag: 'wx'}); return filename;
  });
  const pauseReceipt = await post('暂停接收并保留进度', '/data/paged-runs/' + run.id + '/pause');
  assert.equal(pauseReceipt.status, 'WAITING');
  await page.reload();
  await page.getByLabel('读取既有分页运行', {exact: true}).selectOption(run.id);
  await expect(page.getByRole('button', {name: '提交下一页原文件', exact: true})).toBeVisible();
  await governanceToggle.click();
  const waiting = await refreshRun(run.id);
  assert.equal(waiting.status, 'WAITING'); assert.equal(waiting.error_code, 'PAGE_OPERATOR_PAUSED');
  assert.deepEqual(preservedProgress(waiting), preservedProgress(beforePause));
  await expect(page.getByRole('button', {name: '提交下一页原文件', exact: true})).toBeDisabled();
  await expect(page.getByRole('button', {name: '暂停接收并保留进度', exact: true})).toBeDisabled();
  await expect(page.getByLabel('分页治理理由', {exact: true})).toHaveValue('');
  await expect(page.getByRole('button', {name: '按原预算显式续作', exact: true})).toBeDisabled();
  const retainedPage = page.waitForResponse(r => r.request().method() === 'GET' && r.url().endsWith('/data/paged-runs/' + run.id + '/pages/0'));
  await page.getByRole('button', {name: '查询第 1 页收据', exact: true}).click();
  const retainedResponse = await retainedPage; assert.ok(retainedResponse.ok());
  assert.deepEqual(await retainedResponse.json(), beforePause.receipts[0]);
  await page.getByLabel('分页治理理由', {exact: true}).fill('合成验收：按相同冻结计划与剩余预算显式续作，不重置计数');
  await expect(page.getByRole('button', {name: '按原预算显式续作', exact: true})).toBeEnabled();
  const resumeReceipt = await post('按原预算显式续作', '/data/paged-runs/' + run.id + '/resume');
  assert.equal(resumeReceipt.status, 'RECEIVING');
  const afterResume = await refreshRun(run.id);
  assert.equal(afterResume.status, 'RECEIVING');
  assert.deepEqual(preservedProgress(afterResume), preservedProgress(beforePause));
  await expect(page.getByRole('button', {name: '按原预算显式续作', exact: true})).toBeDisabled();
  await expect(page.getByRole('button', {name: '提交下一页原文件', exact: true})).toBeEnabled();
  await page.getByLabel('恢复用原页文件', {exact: true}).setInputFiles(recoveryFiles);
  await expect(page.getByText('恢复文件摘要已计算，尚未提交。', {exact: true})).toBeVisible();
  save('cont50-ui-pause-resume-progress.json', {before: beforePause, pause_receipt: pauseReceipt, waiting, resume_receipt: resumeReceipt, after: afterResume, preserved_fields: progressKeys, old_pause_receipt_replay: 'BACKEND_TEST_ONLY_NO_UI_ENTRY', browser_reload: true, restored_file_sha256: run.spec.pages.map(item => item.raw_sha256), process_restart: false});
  // Close the same disclosure so the later source-withdrawal journey opens it normally.
  await governanceToggle.click();
  // Real backend commits page 2; only response delivery is interrupted. No mocked success.
  let dropped = false;
  const page2url = '**/api/v1/data/paged-runs/' + run.id + '/pages/1';
  await page.route(page2url, async route => {
    if (route.request().method() !== 'POST' || dropped) return route.continue();
    const response = await route.fetch(); const value = await response.json();
    assert.ok(response.ok()); save('cont50-ui-response-lost-after-page-commit.json', {status: response.status(), value});
    dropped = true; await route.abort('failed');
  });
  await page.getByRole('button', {name: '提交下一页原文件', exact: true}).click();
  await expect(page.getByRole('button', {name: '沿用原请求核对结果', exact: true})).toBeVisible();
  assert.ok(dropped);
  const pageReceipt = page.waitForResponse(r => r.request().method() === 'GET' && r.url().endsWith('/data/paged-runs/' + run.id + '/pages/1'));
  await page.getByRole('button', {name: '查询第 2 页收据', exact: true}).click();
  const durable = await (await pageReceipt).json(); assert.equal(durable.accepted_rows, 10);
  await page.unroute(page2url);
  const replay = await post('沿用原请求核对结果', '/data/paged-runs/' + run.id + '/pages/1');
  assert.equal(replay.id, durable.id); assert.equal(replay.duplicate, true);
  let current = await refreshRun(run.id); assert.equal(current.accepted_rows, 20); assert.equal(current.next_sequence, 2);
  await expect(page.getByRole('button', {name: '提交下一页原文件', exact: true})).toBeEnabled();
  await post('提交下一页原文件', '/data/paged-runs/' + run.id + '/pages/2');
  await expect(page.getByRole('button', {name: '核验并发布固定快照', exact: true})).toBeEnabled();
  const published = await post('核验并发布固定快照', '/data/paged-runs/' + run.id + '/publish');
  assert.ok(published.dataset_id); assert.equal(published.qualification, 'UNKNOWN');
  await page.reload(); await page.getByLabel('读取既有分页运行', {exact: true}).selectOption(run.id);
  await expect(page.getByRole('button', {name: '打开已发布快照用于研究', exact: true})).toBeVisible();
  current = await refreshRun(run.id); assert.equal(current.status, 'PUBLISHED'); assert.equal(current.receipts.length, 3); assert.equal(current.accepted_rows, 30);
  const downloading = page.waitForEvent('download'); await page.getByRole('button', {name: '下载运行与收据记录', exact: true}).click();
  const recordPath = path.join(out, 'cont50-ui-downloaded-run.json'); await (await downloading).saveAs(recordPath);
  const saved = JSON.parse(fs.readFileSync(recordPath)); assert.equal(saved.publication_receipt.dataset_id, published.dataset_id); assert.equal(saved.spec.pages.length, 3);
  // Create and execute a real fixed rule experiment through the existing user workflow.
  await page.getByRole('button', {name: '打开已发布快照用于研究', exact: true}).click();
  await page.getByRole('button', {name: '用于新实验', exact: true}).click();
  await page.getByRole('button', {name: '创建实验', exact: true}).click();
  await page.getByLabel('实验名称', {exact: true}).fill('CONT50 合成分页固定报告');
  await page.getByLabel(/^数据快照/).selectOption(published.dataset_id);
  await page.getByLabel(/^基线策略/).selectOption('momentum');
  await page.getByRole('button', {name: '下一步', exact: true}).click();
  await page.getByLabel('最多持仓证券数', {exact: true}).fill('1');
  await page.getByRole('button', {name: '下一步', exact: true}).click();
  const experiment = await post('确认创建实验', '/experiments');
  await post('启动回测', '/experiments/' + experiment.id + '/runs');
  await expect(page.getByRole('heading', {name: '研究净值', exact: true})).toBeVisible({timeout: 60000});
  const reportDownload = page.waitForEvent('download');
  await page.getByRole('button', {name: '完整 JSON', exact: true}).click();
  const reportPath = path.join(out, 'cont50-ui-fixed-research-report.json'); await (await reportDownload).saveAs(reportPath);
  const report = JSON.parse(fs.readFileSync(reportPath));
  assert.equal(report.status, 'COMPLETED'); assert.equal(report.experiment_id, experiment.id);
  assert.equal(report.manifest.dataset_id, published.dataset_id); assert.equal(report.synthetic, true);
  assert.equal(report.research_conclusion, 'INCONCLUSIVE');
  await page.getByRole('link', {name: '数据中心', exact: true}).click();
  await page.getByLabel('读取既有分页运行', {exact: true}).selectOption(run.id);
  await page.locator('summary').filter({hasText: /^固定研究报告与完整复核包$/}).click();
  await page.getByLabel('完整复核绑定的已完成实验', {exact: true}).selectOption(experiment.id);
  await page.getByLabel('完整复核 PIT 截止时点', {exact: true}).fill('2025-02-28T23:59:59+08:00');
  const bundleResponse = page.waitForResponse(r => r.request().method() === 'GET' && r.url().includes('/data/paged-runs/' + run.id + '/bundle?'));
  await page.getByRole('button', {name: '读取固定研究完整复核包', exact: true}).click();
  assert.ok((await bundleResponse).ok());
  const anchor = (await page.getByTestId('continuity-bundle-anchor').innerText()).trim();
  assert.match(anchor, /^[a-f0-9]{64}$/);
  save('cont50-continuity-anchor.json', {sha256: anchor, origin: 'AUTHENTICATED_EXPORT_UI', source: 'AUTHENTICATED_EXPORT_UI'});
  const bundleDownload = page.waitForEvent('download');
  await page.getByRole('button', {name: '下载固定研究完整复核包', exact: true}).click();
  const bundlePath = path.join(out, 'cont50-continuity-bundle.json'); await (await bundleDownload).saveAs(bundlePath);
  const envelope = JSON.parse(fs.readFileSync(bundlePath));
  assert.equal(envelope.bundle_sha256, anchor);
  assert.equal(crypto.createHash('sha256').update(envelope.canonical_bundle_json).digest('hex'), anchor);
  assert.equal(envelope.bundle.research.identifier, experiment.id);
  assert.equal(envelope.bundle.evidence.publication_receipt.dataset_id, published.dataset_id);
  assert.equal(envelope.bundle.pit_queries.length, 2);
  const historical = envelope.bundle.pit_queries.find(q => q.mode === 'historical');
  const replayAtOldTime = envelope.bundle.pit_queries.find(q => q.mode === 'replay');
  assert.equal(historical.rows.length, 30); assert.equal(replayAtOldTime.rows.length, 0);
  await page.getByLabel('待核验的完整复核包', {exact: true}).setInputFiles(bundlePath);
  await page.getByLabel('独立保存的完整复核 SHA256', {exact: true}).fill(anchor);
  const verified = await post('核验原件至固定研究报告', '/data/continuity-replay/verify');
  assert.equal(verified.status, 'EXACT'); assert.equal(verified.research.status, 'EXACT');
  assert.equal(verified.research.identifier, experiment.id); assert.equal(verified.qualification, 'UNKNOWN');
  assert.equal(verified.live_authorized, false); assert.equal(verified.research_decision, 'INCONCLUSIVE');
  // A wrong externally supplied anchor must reject, not confer any current permission.
  await page.getByLabel('独立保存的完整复核 SHA256', {exact: true}).fill('0'.repeat(64));
  const rejected = await post('核验原件至固定研究报告', '/data/continuity-replay/verify');
  assert.equal(rejected.status, 'REJECTED'); assert.equal(rejected.live_authorized, false);
  await page.screenshot({path: path.join(out, 'cont50-ui-fixed-report-verification.png'), fullPage: true});
  await page.locator('summary').filter({hasText: /^取消、显式续作与来源治理$/}).click();
  await page.getByLabel('分页治理理由', {exact: true}).fill('合成浏览器验收：撤回后保留历史接收事实，不授予新行情资格');
  await post('撤回该来源的新动作资格', '/data/source-versions/' + source.id + '/withdraw');
  current = await refreshRun(run.id); assert.equal(current.current_eligibility, 'BLOCKED');
  const historic = await post('核验并发布固定快照', '/data/paged-runs/' + run.id + '/publish'); assert.equal(historic.dataset_id, published.dataset_id);
  await page.screenshot({path: path.join(out, 'cont50-ui-durable-pages.png'), fullPage: true});
  await page.getByRole('button', {name: '打开已发布快照用于研究', exact: true}).click();
  await expect(page.getByRole('button', {name: '用于新实验', exact: true})).toBeVisible();
  assert.deepEqual(errors, []);
  save('cont50-ui-summary.json', {status: 'PASS', actual_backend: true, mode: 'SYNTHETIC_PAGED', synthetic: true, qualification: 'UNKNOWN', source_id: source.id, run_id: run.id, dataset_id: published.dataset_id, experiment_id: experiment.id, report_status: report.status, bundle_sha256: anchor, report_replay_status: verified.research.status, full_process_restart_tested_here: false, flows: ['ordinary-source-declaration-with-explicit-units', 'browser-sha-three-page-frozen-plan', 'owner-ui-pause-browser-reload-explicit-resume-and-original-file-reattachment-preserve-budget', 'real-commit-response-loss-receipt-query-and-same-request-replay', 'single-durable-publication', 'reload-and-downloaded-receipts', 'source-withdrawal-retains-historical-publication', 'actual-worker-fixed-rule-report-and-download', 'complete-original-page-pit-report-bundle-download', 'external-anchor-numerical-and-governance-verification', 'wrong-anchor-rejection'], page_errors: errors});
  console.log('PASS CONT50 ordinary synthetic paging, response-loss recovery, durable publish and historical evidence');
} catch (error) {
  await page.screenshot({path: path.join(out, 'cont50-ui-failure.png'), fullPage: true});
  throw error;
} finally {await browser.close();}
