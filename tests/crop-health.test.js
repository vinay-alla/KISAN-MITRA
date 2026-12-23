import test from 'node:test';
import assert from 'node:assert/strict';
import './helpers/env.js';
import './helpers/dict.js';

const { demoCheck, historyItemHtml, renderCropHealth, resultHtml } = await import('../js/pages/crop-health.js');
const { store } = await import('../js/store.js');
const D = await import('../js/data.js');
const { canAccess } = await import('../js/logic.js');

const result = { issueId: 'early-blight', issue: 'Early blight', confidence: 'medium', symptoms: ['Ringed spots'], firstSteps: ['Remove leaves'], kvk: 'If it spreads.' };
const check = (extra = {}) => ({ id: 3, crop: 'Tomato', source: 'claude', thumbnail: null, at: '2026-12-04T08:00:00Z', result, ...extra });

test('every result carries the "not a diagnosis" note and where to get help', () => {
  for (const c of [check(), check({ source: 'demo' }), demoCheck('Onion')]) {
    const html = resultHtml(c);
    assert.match(html, /This is not a diagnosis/);
    assert.match(html, /tel:18001801551/);
    assert.match(html, /https:\/\/kvk\.icar\.gov\.in\//);
  }
});

test('an example result is labelled as one, a real result is not', () => {
  assert.match(resultHtml(demoCheck('Onion')), /Demo result: AI is not set up here/);
  assert.match(resultHtml(demoCheck('Onion')), /your photo was not analysed/);
  assert.doesNotMatch(resultHtml(check()), /Demo result/);
  assert.match(resultHtml(check()), /Medium confidence/);
});

test('model text is escaped and only image data URLs are shown', () => {
  const nasty = { ...result, issue: '<img src=x onerror=alert(1)>', symptoms: ['<script>x</script>'], kvk: '<b>k</b>' };
  const html = resultHtml(check({ result: nasty })) + historyItemHtml(check({ result: nasty, thumbnail: 'https://tracker.example/p.png' }));
  assert.ok(!html.includes('<img src=x') && !html.includes('<script>') && !html.includes('<b>k</b>') && !html.includes('tracker.example'));
});

test('the demo result and the note follow the language', () => {
  store.set({ language: 'मराठी' });
  const html = resultHtml(demoCheck('Onion'));
  store.set({ language: 'English' });
  assert.match(html, /हे निदान नाही/);
  assert.match(html, /तुमचा फोटो तपासलेला नाही/);
});

test('it is a farmer page, separate from quality grading', () => {
  assert.ok(D.FARMER_MORE_NAV.some((n) => n.path === '#/crop-health'));
  assert.ok(D.FARMER_MORE_NAV.some((n) => n.path === '#/quality-check'));
  assert.equal(canAccess('buyer', '/crop-health'), false);
  assert.match(renderCropHealth().html, /ch-file/);
});
