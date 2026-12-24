// The app fetches a page when it is opened (js/pages.js). The tests draw all of them, so this fetches all of them, for every role and language.
import { USERS } from './env.js';
import './dict.js';

const { ROUTES, loadPage } = await import('../../js/pages.js');
const { allTexts } = await import('../../js/pages/legal.js');
const { store } = await import('../../js/store.js');
const before = store.get().user;
for (const user of Object.values(USERS)) { store.set({ user }); await loadPage('/'); }
store.set({ user: before });
await Promise.all([...Object.keys(ROUTES), '/lots/x', '/market/x', '/chats/x', '/contracts/x'].map(loadPage));
await allTexts();
