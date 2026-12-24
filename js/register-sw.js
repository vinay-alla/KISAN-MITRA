// @ts-check
// Low-connectivity support: cache the app shell so the UI keeps working on flaky rural networks instead of failing to load entirely.
// A file of its own (not an inline script) so the page can run under a content-security policy that forbids inline scripts.
if ('serviceWorker' in navigator) {
  const worker = navigator.serviceWorker;
  // Only once the first screen is up (app.js says so): on a slow line the cache must not compete with it.
  window.addEventListener('km:started', () => setTimeout(() => {
    worker.register('./sw.js').then(() => worker.ready).then((registration) => {
      // The worker keeps one language, not all: the one this page has fetched.
      const keep = performance.getEntriesByType('resource').map((r) => r.name).filter((url) => /\/js\/lang\/[^?]+\.js$/.test(url));
      if (keep.length) registration.active?.postMessage({ keep });
    }).catch(() => {});
  }, 1000), { once: true });
  // A new version took over while this page was open. Start again on the new scripts at the next change of screen, not at once:
  // someone may be in the middle of typing. The very first worker of a first visit is not a new version.
  if (worker.controller) {
    worker.addEventListener('controllerchange', () => {
      window.addEventListener('hashchange', () => location.reload(), { once: true });
    }, { once: true });
  }
}
