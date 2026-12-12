// @ts-check
// The route table. Each page lives in its own module under ./pages/.
import { renderAdmin } from './pages/admin.js';
import { renderAlerts } from './pages/alerts.js';
import { renderAssistant } from './pages/assistant.js';
import { renderBrowseLots } from './pages/buyer-browse.js';
import { renderBuyerHome } from './pages/buyer-home.js';
import { renderMyOffers } from './pages/buyer-offers.js';
import { renderFarmerSuppliers } from './pages/buyer-suppliers.js';
import { renderBuyers } from './pages/buyers.js';
import { renderChat, renderChats } from './pages/chats.js';
import { renderContract, renderContracts } from './pages/contracts.js';
import { renderCropHealth } from './pages/crop-health.js';
import { renderCropSuggestions } from './pages/crop-suggestions.js';
import { renderDemands } from './pages/demands.js';
import { renderEarnings } from './pages/earnings.js';
import { renderFpoOperatorHome } from './pages/fpo-home.js';
import { renderFpoMembers } from './pages/fpo-members.js';
import { renderFPO } from './pages/fpo.js';
import { renderGrievances } from './pages/grievances.js';
import { renderHistory } from './pages/history.js';
import { renderHome } from './pages/home.js';
import { renderLogin } from './pages/login.js';
import { renderPrivacy, renderTerms } from './pages/legal.js';
import { renderWelcome } from './pages/welcome.js';
import { renderLogistics } from './pages/logistics.js';
import { renderLotDetail } from './pages/lot-detail.js';
import { renderLots } from './pages/lots.js';
import { renderMarket } from './pages/market.js';
import { renderOrders } from './pages/orders.js';
import { renderProfile } from './pages/profile.js';
import { renderQualityCheck } from './pages/quality.js';
import { renderWeather } from './pages/weather.js';
import { store } from './store.js';

// Used by app.js and the tests.
export { validLotDraft } from './pages/shared.js';
export { agentExtrasHtml } from './pages/assistant.js';
export { navigateTo } from './pages/shared.js';
export { setNavigator } from './pages/shared.js';

/* ---------------- ROUTES ---------------- */

export const ROUTES = {
  '/login': renderLogin,
  '/welcome': renderWelcome,
  '/privacy': renderPrivacy,
  '/terms': renderTerms,
  '/': () => {
    const role = store.get().user?.role;
    if (role === 'buyer') return renderBuyerHome();
    if (role === 'fpo_operator') return renderFpoOperatorHome();
    return renderHome();
  },
  '/market': () => renderMarket(),
  '/lots': renderLots,
  '/orders': renderOrders,
  '/profile': renderProfile,
  '/buyers': renderBuyers,
  '/fpo': renderFPO,
  '/quality-check': renderQualityCheck,
  '/assistant': renderAssistant,
  '/browse': renderBrowseLots,
  '/offers': renderMyOffers,
  '/farmers': renderFarmerSuppliers,
  '/logistics': renderLogistics,
  '/weather': renderWeather,
  '/history': renderHistory,
  '/crop-suggestions': renderCropSuggestions,
  '/fpo-members': renderFpoMembers,
  '/grievances': renderGrievances,
  '/demands': renderDemands,
  '/alerts': renderAlerts,
  '/chats': renderChats,
  '/contracts': renderContracts,
  '/earnings': renderEarnings,
  '/crop-health': renderCropHealth,
  '/admin': () => renderAdmin(),
};

export function renderDynamic(path) {
  if (path.startsWith('/admin/')) return renderAdmin(path.slice('/admin/'.length));
  if (path.startsWith('/contracts/')) return renderContract(path.slice('/contracts/'.length));
  if (path.startsWith('/chats/')) return renderChat(path.slice('/chats/'.length));
  if (path.startsWith('/lots/')) return renderLotDetail(path.slice('/lots/'.length));
  if (path.startsWith('/market/')) return renderMarket(path.slice('/market/'.length));
  return null;
}
