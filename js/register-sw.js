// @ts-check
// Low-connectivity support: cache the app shell so the UI keeps working on flaky rural networks instead of failing to load entirely.
// A file of its own (not an inline script) so the page can run under a content-security policy that forbids inline scripts.
if ('serviceWorker' in navigator) {
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('./sw.js').catch(() => {});
  });
}
