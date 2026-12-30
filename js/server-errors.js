// @ts-check
// The server refuses in English. A fixed sentence is looked up as it is; one with a value inside ("Price must be at least 1.") is matched
// against these forms, so the sentence and the words in it can be shown in the reader's language. The translations are in js/lang/errors/,
// one file per language, fetched the first time the server refuses something: they are rare, and a first visit should not wait for them.
// server/tests/test_error_language.py fails if the server can send a sentence that is neither translated nor listed there as internal.
import { currentLangCode, t } from './i18n.js';

export const FORMS = [
  'This account is suspended. Reason: {reason}',
  'This action is only available to: {roles}.',
  'Delivery must start {min} to {max} days from today.',
  'The delivery window must end on or after it starts and last at most {max} days.',
  '{field} must be a date like 2026-12-31.',
  '{field} should look like {example}.',
  'Wait {seconds} seconds before asking for another code.',
  'You have reached the hourly AI limit ({max}). Try again later.',
  'You can keep at most {max} alerts. Delete one first.',
  'This number is registered as a {role}.',
  'That price is far from the {crop} prices we know (about ₹{price} per quintal). Please check it is per quintal.',
  'You only have {quantity} qtl of {crop} available to pool.',
  'This pool only has room for {quantity} more quintals.',
  'Mandi feed unavailable: {reason}',
  'You already have {max} unanswered contract offers. Withdraw one first.',
  'A document can be at most {max} KB. Photograph it closer or scan it smaller.',
  'You can attach at most {max} documents. Remove one first.',
  'This demand is for {crop}, but that lot is {other}.',
  'A {status} offer cannot be withdrawn.',
  'A {status} offer cannot be declined.',
  "Order is at '{stage}'; the next step is '{next}'.",
  'Quantity cannot exceed the {quantity} quintals on offer.',
  '{field} must be under ₹1,000 crore. Lower the price or the quantity.',
  '{field} must be at least {min} characters.',
  '{field} must be at most {max} characters.',
  '{field} must be a whole number.',
  '{field} must be a number.',
  '{field} must be at least {min}.',
  '{field} must be at most {max}.',
  '{field} is required.',
  '{field} not found.',
];

/** @type {Record<string, () => Promise<{ default: Record<string, string> }>>} */
const FILES = {
  hi: () => import('./lang/errors/hi.js'), mr: () => import('./lang/errors/mr.js'), bn: () => import('./lang/errors/bn.js'),
  te: () => import('./lang/errors/te.js'), ta: () => import('./lang/errors/ta.js'),
};

const PATTERNS = FORMS.map((form) => {
  const names = [...form.matchAll(/\{(\w+)\}/g)].map((m) => m[1]);
  const source = form.split(/\{\w+\}/).map((part) => part.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('(.+?)');
  return { form, names, pattern: new RegExp(`^${source}$`, 's') };
});

/** What the server said, in the reader's language; English when there is no translation, or it cannot be fetched.
 * @param {string | undefined} message
 * @returns {Promise<string>} */
export async function serverError(message) {
  const code = currentLangCode();
  if (!message || code === 'en' || t(message) !== message) return t(message || '');
  const text = new Map(Object.entries(await FILES[code]().then((file) => file.default, () => ({}))));
  /** @param {string} s */
  const say = (s) => text.get(s) || t(s);
  /** A word the server put in a sentence: a crop, a field, a stage, or lower-case names such as "farmer, fpo_operator". @param {string} value */
  const word = (value) => (say(value) !== value ? say(value) : value.split(', ').map((part) => {
    const title = part === 'fpo_operator' ? 'FPO Operator' : part.charAt(0).toUpperCase() + part.slice(1);
    return say(title) === title ? part : say(title);
  }).join(', '));

  if (say(message) !== message) return say(message);
  for (const { form, names, pattern } of PATTERNS) {
    const found = pattern.exec(message);
    if (!found || say(form) === form) continue;
    // a reason is what an admin typed: never touched
    const values = new Map(names.map((name, i) => [name, name === 'reason' ? found[i + 1] : word(found[i + 1])]));
    return say(form).replace(/\{(\w+)\}/g, (whole, name) => values.get(name) ?? whole);
  }
  return message;
}
