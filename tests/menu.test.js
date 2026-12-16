import { test } from 'node:test';
import assert from 'node:assert/strict';
import { groupMenu, menuHtml } from '../js/menu.js';
import { FARMER_MORE_NAV, BUYER_MORE_NAV, FPO_OPERATOR_MORE_NAV } from '../js/data.js';

const ADMIN = { path: '#/admin', label: 'Admin', icon: 'shield' };
const MENUS = { farmer: FARMER_MORE_NAV, buyer: BUYER_MORE_NAV, fpo_operator: FPO_OPERATOR_MORE_NAV };

test('every menu link of every role appears in exactly one named group', () => {
  for (const [role, items] of Object.entries(MENUS)) {
    const withAdmin = [...items, ADMIN];
    const groups = groupMenu(withAdmin);
    const shown = groups.flatMap((g) => g.items.map((i) => i.path));
    assert.deepEqual([...shown].sort(), withAdmin.map((i) => i.path).sort(), role);
    assert.ok(!groups.some((g) => g.title === 'More'), `${role} has a link that no group names`);
  }
});

test('a link that no group names is still shown, and empty groups are left out', () => {
  const groups = groupMenu([{ path: '#/something-new', label: 'New', icon: 'info' }]);
  assert.deepEqual(groups.map((g) => g.title), ['More']);
  assert.equal(groups[0].items[0].path, '#/something-new');
});

test('the menu marks the current page', () => {
  const html = menuHtml(FARMER_MORE_NAV, (path) => path === '#/weather');
  assert.equal(html.match(/aria-current="page"/g)?.length, 1);
  assert.match(html, /href="#\/weather" aria-current="page"/);
  for (const item of FARMER_MORE_NAV) assert.ok(html.includes(`href="${item.path}"`), item.path);
});
