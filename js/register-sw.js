// @ts-check
// Low-connectivity support: cache the app shell so the UI keeps working on flaky rural networks instead of failing to load entirely.
// A file of its own (not an inline script) so the page can run under a content-security policy that forbids inline scripts.
if ('serviceWorker' in navigator) {
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('./sw.js').catch(() => {});
  });
  // A new version took over while this page was open. Start again on the new scripts at the next change of screen, not at once:
  // someone may be in the middle of typing. The very first worker of a first visit is not a new version.
  if (navigator.serviceWorker.controller) {
    navigator.serviceWorker.addEventListener('controllerchange', () => {
      window.addEventListener('hashchange', () => location.reload(), { once: true });
    }, { once: true });
  }
}
