// Every translation at once, in the shape the tests read: DICT[english] = { hi, mr, bn, te, ta } and NAMES[english] = [hi, mr, bn, te, ta].
// The app itself loads one language at a time (js/i18n.js). Importing this also loads all of them into it.
import './env.js';

const { loadLanguage } = await import('../../js/i18n.js');
export const CODES = ['hi', 'mr', 'bn', 'te', 'ta'];
export const DICT = {};
export const NAMES = {};
for (const [i, code] of CODES.entries()) {
  const file = await import(`../../js/lang/${code}.js`);
  for (const [key, text] of Object.entries(file.default)) (DICT[key] ||= {})[code] = text;
  for (const [name, text] of Object.entries(file.NAMES)) (NAMES[name] ||= [])[i] = text;
  await loadLanguage(code);
}
