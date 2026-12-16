// @ts-check
// The languages the app offers, in one place. `name` is what is stored on the account and shown on the
// buttons; `locale` is what speech recognition and spoken replies ask the browser for.
// server/messages.py holds the same list for the text the server writes.
export const LANGS = [
  { code: 'en', name: 'English', locale: 'en-IN', greeting: 'Namaste' },
  { code: 'hi', name: 'हिंदी', locale: 'hi-IN', greeting: 'नमस्ते' },
  { code: 'bn', name: 'বাংলা', locale: 'bn-IN', greeting: 'নমস্কার' },
  { code: 'mr', name: 'मराठी', locale: 'mr-IN', greeting: 'नमस्कार' },
  { code: 'te', name: 'తెలుగు', locale: 'te-IN', greeting: 'నమస్తే' },
  { code: 'ta', name: 'தமிழ்', locale: 'ta-IN', greeting: 'வணக்கம்' },
];
