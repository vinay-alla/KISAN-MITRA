// What a buyer is told about a farmer's lot: nothing is claimed that nobody checked, and a missing price is not zero.
import './helpers/dict.js';
import test from 'node:test';
import assert from 'node:assert/strict';
import { store } from '../js/store.js';
import { chooseLanguage } from '../js/i18n.js';
import { askingPriceHtml, lotTrustHtml } from '../js/pages/shared.js';

const real = { id: 'LOT-1', farmerLotId: 'LOT-1', farmerReputation: null };

test('a real farmer\'s lot says "Phone verified" only when the phone was, and never plain "Verified"', () => {
  store.setLanguage('English');
  assert.match(lotTrustHtml({ ...real, verified: true }), />Phone verified</);
  assert.equal(lotTrustHtml({ ...real, verified: false }), '');
  assert.match(lotTrustHtml({ id: 'S', verified: true }), />Verified</, 'the sample lots of the demo keep their sample badge');
  assert.match(lotTrustHtml({ id: 'S', verified: false }), />Unverified</);
});

test('a lot without an asking price says so, in the reader\'s language, instead of zero rupees', async () => {
  store.setLanguage('English');
  assert.match(askingPriceHtml({ askingPrice: 1600 }), /₹1,600[\s\S]*per quintal/);
  assert.match(askingPriceHtml({ askingPrice: 0 }), /No asking price/);
  assert.doesNotMatch(askingPriceHtml({ askingPrice: 0 }), /₹/);
  await chooseLanguage('हिंदी');
  assert.match(askingPriceHtml({ askingPrice: 0 }), /भाव नहीं बताया/);
  store.setLanguage('English');
});
