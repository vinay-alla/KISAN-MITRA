import test from 'node:test';
import assert from 'node:assert/strict';
import { USERS } from './helpers/env.js';

const { store } = await import('../js/store.js');
const { agentExtrasHtml } = await import('../js/pages/assistant.js');
const { validLotDraft } = await import('../js/pages/shared.js');
const { DICT } = await import('./helpers/dict.js');

const msg = {
  tools: [{ name: 'get_mandi_prices' }, { name: 'compare_net_returns', count: 4 }, { name: 'get_mandi_prices' }, { name: 'made_up' }],
  drafts: [{ crop: 'Onion', quantity: 40, grade: 'Grade A' }],
  sources: [{ title: 'PMFBY', url: 'https://www.pib.gov.in/x' }, { title: 'bad', url: 'javascript:alert(1)' }],
};

test.afterEach(() => store.set({ language: 'English' }));

test('shows each tool once, the draft as not yet created, and only https sources', () => {
  store.login(USERS.farmer);
  const html = agentExtrasHtml(msg);
  assert.equal((html.match(/Checked prices/g) || []).length, 1);
  assert.match(html, /Compared 4 ways to sell/);
  assert.match(html, /Draft lot — not created yet/);
  assert.match(html, /data-draft=/);
  assert.match(html, /https:\/\/www\.pib\.gov\.in\/x/);
  assert.doesNotMatch(html, /javascript:|made_up/);
});

test('labels are translated', () => {
  for (const language of ['हिंदी', 'मराठी']) {
    store.set({ language });
    assert.doesNotMatch(agentExtrasHtml(msg), /Checked prices|Draft lot|Review and create/);
  }
  for (const key of ['Checked the forecast', 'Checked the weather', 'Looked at your lots', 'Prepared a draft lot', 'Read scheme notes']) assert.ok(DICT[key]?.hi && DICT[key]?.mr, key);
});

test('hostile or malformed stored data is rejected or escaped', () => {
  const evil = '<img src=x onerror=alert(1)>';
  const html = agentExtrasHtml({ tools: 'nope', drafts: [{ crop: evil, quantity: 1, grade: 'Grade A' }], sources: [{ title: evil, url: `https://pib.gov.in/"${evil}` }] });
  assert.ok(!html.includes(evil));
  assert.doesNotMatch(html, /data-draft/);
  for (const bad of [null, {}, { crop: 'Onion', quantity: -1, grade: 'Grade A' }, { crop: 'Onion', quantity: '40', grade: 'Grade A' }, { crop: 'Onion', quantity: 4, grade: 'Gold' }]) {
    assert.equal(validLotDraft(bad), false);
  }
  assert.equal(agentExtrasHtml({}).trim(), '');
});
