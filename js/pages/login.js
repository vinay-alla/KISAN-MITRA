// @ts-check
// The login page.
import { api } from '../api.js';
import { hashPassword, verifyPassword } from '../crypto.js';
import * as D from '../data.js';
import { names, t, tf } from '../i18n.js';
import { icon, kisanMitraMark } from '../icons.js';
import { remoteLogin, remoteLoginWithCode, remoteRegister } from '../remote.js';
import { store } from '../store.js';
import { toast } from '../ui.js';
import { esc, isValidIndianMobile } from '../util.js';
import { askForCode, codeStepHtml, countdown, loginLinksHtml, newPasswordHtml, readCode } from './otp-flow.js';
import { navigateTo, wireLocateButton } from './shared.js';

/* ---------------- LOGIN ---------------- */

export function renderLogin() {
  const html = `
    <div class="page-photo-bg"></div>
    <div class="min-h-screen flex flex-col page-enter relative">
      <div class="relative z-10 flex flex-col items-center px-4 pt-10 pb-6 shrink-0">
        <div class="w-16 h-16 rounded-2xl bg-white/95 backdrop-blur flex items-center justify-center shadow-soft mb-2">${kisanMitraMark('w-12 h-12')}</div>
        <h1 class="font-display text-3xl font-extrabold text-white drop-shadow-md">${t('Kisan Mitra')}</h1>
        <p class="text-white/90 text-xs font-semibold text-center mt-1 max-w-[280px] drop-shadow">${t('Market intelligence &amp; buyer matching for better price realisation')}</p>
      </div>

      <div class="flex-1 flex items-start justify-center px-4 relative z-10 pb-10">
        <div class="w-full max-w-sm">
          <div class="grid grid-cols-3 gap-2 mb-4">
            <button data-role="farmer" class="role-card flex flex-col items-center gap-1.5 py-3 px-1" data-active="true">
              <img src="./assets/people/farmer.jpg" alt="${esc(t('Farmer'))}" class="role-avatar" />
              <span class="font-display font-bold text-xs text-center">${t('Farmer')}</span>
              <span class="text-[9px] text-center">${t('Sell my produce')}</span>
            </button>
            <button data-role="buyer" class="role-card flex flex-col items-center gap-1.5 py-3 px-1" data-active="false">
              <img src="./assets/people/buyer.jpg" alt="${esc(t('Buyer'))}" class="role-avatar" />
              <span class="font-display font-bold text-xs text-center">${t('Buyer')}</span>
              <span class="text-[9px] text-center">${t('Source produce')}</span>
            </button>
            <button data-role="fpo_operator" class="role-card flex flex-col items-center gap-1.5 py-3 px-1" data-active="false">
              <img src="./assets/people/fpo-operator.jpg" alt="${esc(t('FPO Operator'))}" class="role-avatar" />
              <span class="font-display font-bold text-xs text-center">${t('FPO Operator')}</span>
              <span class="text-[9px] text-center">${t('Pool &amp; sell lots')}</span>
            </button>
          </div>

          <div class="card p-5 shadow-soft bg-white/95 backdrop-blur">
            <div class="grid grid-cols-2 bg-muted rounded-xl p-1 mb-4">
              <button type="button" data-mode="signup" class="mode-btn rounded-lg py-2 text-sm font-bold transition">${t('Create Account')}</button>
              <button type="button" data-mode="login" class="mode-btn rounded-lg py-2 text-sm font-bold transition">${t('Log In')}</button>
            </div>
            <div id="login-fields" class="space-y-3"></div>
            <p id="form-error" class="hidden text-xs font-bold text-destructive bg-destructive/10 rounded-lg px-3 py-2 mt-3"></p>
            <button id="login-submit" class="w-full mt-4 bg-primary text-primary-foreground font-display font-bold py-3 rounded-xl hover:opacity-90 transition shadow-soft"></button>
            <div class="flex items-center gap-2 my-4">
              <div class="h-px flex-1 bg-border"></div><span class="text-[10px] text-muted-foreground font-bold">${t('OR')}</span><div class="h-px flex-1 bg-border"></div>
            </div>
            <button id="demo-login" class="w-full border-2 border-primary/30 text-primary font-bold py-2.5 rounded-xl hover:bg-primary-light transition text-sm"></button>
          </div>
          <p class="text-center text-xs text-white/90 font-semibold drop-shadow mt-4">${api.online ? t('Your account is stored on the Kisan Mitra server. Passwords are hashed — but this is still a prototype, so please don’t reuse a real one.') : t('Prototype sign-in — account data stays in this browser only. Please don’t use a real password.')}</p>
          <p class="text-center text-[10px] text-white/75 font-semibold drop-shadow mt-2">${t('Prototype for SIH 2026 (Problem 26132) — prices, buyers, offers &amp; verification shown are illustrative mock data, not live transactions.')}</p>
        </div>
      </div>
    </div>`;

  function mount(root) {
    let role = 'farmer';
    let mode = 'signup';
    const fieldsEl = root.querySelector('#login-fields');
    const roleBtns = root.querySelectorAll('.role-card');
    const modeBtns = root.querySelectorAll('.mode-btn');
    const demoBtn = root.querySelector('#demo-login');
    const submitBtn = root.querySelector('#login-submit');
    const errorEl = root.querySelector('#form-error');

    const passwordField = (id, label) => `
      <div>
        <div class="flex items-center justify-between">
          <label class="text-xs font-bold text-muted-foreground">${t(label)}</label>
          <button type="button" data-toggle-pw="${id}" class="text-[11px] font-bold text-primary">${icon('eye', 'w-3.5 h-3.5')}</button>
        </div>
        <input id="${id}" type="password" placeholder="••••••••" class="w-full border border-border rounded-xl px-3 py-2.5 bg-background mt-1" />
      </div>`;

    function fieldsHtml() {
      const locationField = `
        <div>
          <div class="flex items-center justify-between">
            <label class="text-xs font-bold text-muted-foreground">${t(role === 'farmer' ? 'Village / District' : 'Location')}</label>
            <button type="button" id="locate-btn" class="text-[11px] font-bold text-primary inline-flex items-center gap-1">${icon('pin', 'w-3 h-3')}${t('Use my current location')}</button>
          </div>
          <input id="lf-location" placeholder="${esc(t('e.g. Nashik, Maharashtra'))}" class="w-full border border-border rounded-xl px-3 py-2.5 bg-background mt-1" />
        </div>`;

      if (mode === 'login') {
        return `
          <div><label class="text-xs font-bold text-muted-foreground">${t('Phone Number')}</label><input id="lf-phone" placeholder="+91 98765 43210" class="w-full border border-border rounded-xl px-3 py-2.5 bg-background mt-1" /></div>
          ${passwordField('lf-password', 'Password')}
          ${loginLinksHtml()}`;
      }

      const namePlaceholder = role === 'farmer' ? 'e.g. Ramesh Patil' : role === 'fpo_operator' ? 'e.g. Vikram Kulkarni' : 'e.g. Anjali Shah';
      const phonePlaceholder = role === 'farmer' ? '+91 98765 43210' : role === 'fpo_operator' ? '+91 99887 66554' : '+91 91234 56789';
      const companyField = role === 'buyer'
        ? `<div><label class="text-xs font-bold text-muted-foreground">${t('Company / Firm')}</label><input id="lf-company" placeholder="${esc(names(t('e.g. AgroFresh Exports Pvt Ltd')))}" class="w-full border border-border rounded-xl px-3 py-2.5 bg-background mt-1" /></div>`
        : role === 'fpo_operator'
        ? `<div><label class="text-xs font-bold text-muted-foreground">${t('FPO Name')}</label><input id="lf-fpo" placeholder="${esc(names(t('e.g. Nashik Valley Farmers FPO')))}" class="w-full border border-border rounded-xl px-3 py-2.5 bg-background mt-1" /></div>`
        : '';
      return `
        <div><label class="text-xs font-bold text-muted-foreground">${t('Full Name')}</label><input id="lf-name" placeholder="${esc(names(t(namePlaceholder)))}" class="w-full border border-border rounded-xl px-3 py-2.5 bg-background mt-1" /></div>
        <div><label class="text-xs font-bold text-muted-foreground">${t('Phone Number')}</label><input id="lf-phone" placeholder="${phonePlaceholder}" class="w-full border border-border rounded-xl px-3 py-2.5 bg-background mt-1" /></div>
        ${companyField}
        ${locationField}
        ${passwordField('lf-password', 'Password')}
        ${passwordField('lf-password2', 'Confirm Password')}
        <label class="flex items-start gap-2 text-xs">
          ${api.online && api.policyRequired ? '<input id="lf-policy" type="checkbox" class="mt-0.5 shrink-0" />' : ''}
          <span>${t('I have read the')} <a href="#/privacy" target="_blank" rel="noopener" class="font-bold text-primary underline">${t('Privacy notice')}</a> ${t('and the')} <a href="#/terms" target="_blank" rel="noopener" class="font-bold text-primary underline">${t('Terms of use')}</a>.</span>
        </label>`;
    }

    let liveWeather = null;

    function wireExtras() {
      const locateBtn = fieldsEl.querySelector('#locate-btn');
      const locationInput = fieldsEl.querySelector('#lf-location');
      if (locateBtn) {
        wireLocateButton(locateBtn, ({ location, weather }) => {
          locationInput.value = location;
          if (weather != null) liveWeather = weather;
        });
      }
      fieldsEl.querySelectorAll('[data-toggle-pw]').forEach((btn) => btn.addEventListener('click', () => {
        const input = fieldsEl.querySelector(`#${btn.dataset.togglePw}`);
        input.type = input.type === 'password' ? 'text' : 'password';
      }));
      fieldsEl.querySelector('#use-code')?.addEventListener('click', () => startFlow('login'));
      fieldsEl.querySelector('#forgot-password')?.addEventListener('click', () => startFlow('reset'));
      fieldsEl.querySelector('#use-email-code')?.addEventListener('click', () => startFlow('login', 'email'));
    }

    /* ---- one-time codes: sign up (when the server requires one), log in with a code, forgot password ---- */
    /** @type {null | {kind: 'signup' | 'login' | 'reset', phone: string, stage: 'code' | 'password', body?: object, proof?: string, channel?: 'sms' | 'email'}} */
    let flow = null;
    let stopCountdown = () => {};

    function leaveFlow() {
      stopCountdown();
      flow = null;
      fieldsEl.innerHTML = fieldsHtml(); styleButtons(); wireExtras(); clearError();
    }

    function showCodeStep() {
      if (!flow) return;
      fieldsEl.innerHTML = codeStepHtml(flow.phone, flow.channel);
      fieldsEl.querySelector('#change-number').addEventListener('click', leaveFlow);
      fieldsEl.querySelector('#resend-code').addEventListener('click', async () => {
        if (!flow || busy) return;
        clearError();
        try { stopCountdown(); stopCountdown = countdown(fieldsEl.querySelector('#resend-code'), await askForCode(flow.phone, flow.kind, flow.channel)); } catch (e) { showError(e.message); }
      });
      stopCountdown = countdown(fieldsEl.querySelector('#resend-code'), startingWait);
      styleButtons();
      fieldsEl.querySelector('#lf-code').focus();
    }

    let startingWait = 30;
    // Asks for a code for `phone` and moves to the code screen.
    async function beginCodeStep(kind, phone, body, /** @type {'sms' | 'email'} */ channel = 'sms') {
      setBusy(true);
      try {
        startingWait = await askForCode(phone, kind, channel);
        flow = { kind, phone, stage: 'code', body, channel };
        setBusy(false);
        showCodeStep();
      } catch (e) {
        setBusy(false);
        showError(apiErrorText(e));
      }
    }

    /** @param {'login' | 'reset'} kind  @param {'sms' | 'email'} [channel] */
    function startFlow(kind, channel = 'sms') {
      clearError();
      const phone = fieldsEl.querySelector('#lf-phone')?.value.trim() || '';
      if (!isValidIndianMobile(phone)) { showError('Enter a valid 10-digit mobile number (starting 6–9).'); return; }
      beginCodeStep(kind, phone, undefined, channel);
    }

    async function submitFlow() {
      if (!flow || busy) return;
      clearError();
      if (flow.stage === 'password') {
        const pw = fieldsEl.querySelector('#lf-new-password').value;
        if (pw.length < 6 || pw.length > 128) { showError('Password must be 6–128 characters.'); return; }
        if (pw !== fieldsEl.querySelector('#lf-new-password2').value) { showError('Passwords do not match.'); return; }
        setBusy(true);
        try {
          await api.post('api/auth/password/reset', { phone: flow.phone, proof: flow.proof, password: pw }, { auth: false });
          setBusy(false);
          mode = 'login';
          leaveFlow();
          toast('Password changed. Log in with your new password.', { tone: 'success', icon: 'checkCircle' });
        } catch (e) { setBusy(false); showError(apiErrorText(e)); }
        return;
      }
      const code = readCode(fieldsEl.querySelector('#lf-code').value);
      if (!code) { showError('Enter the 6-digit code.'); return; }
      const { kind, phone } = flow;
      if (kind === 'login') { await viaApi(() => remoteLoginWithCode({ phone, code, role, channel: flow.channel })); return; }
      setBusy(true);
      try {
        const { proof } = await api.post('api/auth/otp/verify', { phone, purpose: kind, code }, { auth: false });
        setBusy(false);
        if (kind === 'signup') { await viaApi(() => remoteRegister({ ...flow.body, proof })); return; }
        flow.proof = proof;
        flow.stage = 'password';
        stopCountdown();
        fieldsEl.innerHTML = newPasswordHtml();
        styleButtons();
      } catch (e) { setBusy(false); showError(apiErrorText(e)); }
    }

    function showError(msg) {
      errorEl.textContent = t(msg);
      errorEl.classList.remove('hidden');
    }
    function clearError() { errorEl.classList.add('hidden'); errorEl.textContent = ''; }

    function styleButtons() {
      roleBtns.forEach((b) => { b.dataset.active = String(b.dataset.role === role); });
      modeBtns.forEach((b) => { b.className = `mode-btn rounded-lg py-2 text-sm font-bold transition ${b.dataset.mode === mode ? 'bg-card shadow text-primary' : 'text-muted-foreground'}`; });
      submitBtn.textContent = flow ? t(flow.stage === 'password' ? 'Set a new password' : 'Verify and continue') : mode === 'signup' ? t('Create my account') : t('Log In');
      demoBtn.textContent = names(t(role === 'farmer' ? 'Try Demo Farmer Account (Ramesh Patil)'
        : role === 'fpo_operator' ? 'Try Demo FPO Operator Account (Vikram Kulkarni)'
        : 'Try Demo Buyer Account (AgroFresh Exports)'));
      demoBtn.classList.toggle('hidden', (api.online && !api.demoMode) || !!flow);   // the server has switched demo accounts off
    }

    // Sign-in against the backend: its messages are already user-ready, except the role mismatch.
    function apiErrorText(e) {
      if (e.code === 'role_mismatch') {
        const label = ROLE_LABEL[e.details?.role] || e.details?.role;
        return tf('This number is registered as a {role}. Choose "{role}" above to log in.', { role: t(label) });
      }
      if (e.code === 'account_suspended') return `${t('This account is suspended.')} ${t('Reason')}: ${e.details?.reason || ''}`;
      return e.message || 'Something went wrong. Please try again.';
    }
    async function viaApi(action) {
      setBusy(true);
      try {
        const user = await action();
        setBusy(false);
        toast(tf('Welcome, {name}!', { name: user.name }), { tone: 'success', icon: 'checkCircle' });
        navigateTo('#/', true);
      } catch (e) {
        setBusy(false);
        showError(apiErrorText(e));
      }
    }

    const ROLE_LABEL = { farmer: 'Farmer', buyer: 'Buyer', fpo_operator: 'FPO Operator' };
    let busy = false;

    // Hashing takes a moment (deliberately), so lock the form while it runs.
    function setBusy(on) {
      busy = on;
      submitBtn.disabled = on;
      demoBtn.disabled = on;
      if (on) submitBtn.textContent = t('Please wait…'); else styleButtons();
    }

    function doLogin(user) {
      // Credentials must never end up in the session object.
      const { password, passwordHash, ...session } = user;
      store.login(session);
      toast(tf('Welcome, {name}!', { name: session.name }), { tone: 'success', icon: 'checkCircle' });
      navigateTo('#/', true);
    }

    async function ensureAccount(defaults, password) {
      let account = store.findAccount(defaults.phone);
      if (!account) {
        account = { ...defaults, passwordHash: await hashPassword(password) };
        store.createAccount(account);
      }
      return account;
    }

    roleBtns.forEach((b) => b.addEventListener('click', () => {
      role = b.dataset.role; liveWeather = null; stopCountdown(); flow = null;
      fieldsEl.innerHTML = fieldsHtml(); styleButtons(); wireExtras(); clearError();
    }));

    modeBtns.forEach((b) => b.addEventListener('click', () => {
      mode = b.dataset.mode; liveWeather = null; stopCountdown(); flow = null;
      fieldsEl.innerHTML = fieldsHtml(); styleButtons(); wireExtras(); clearError();
    }));

    submitBtn.addEventListener('click', async () => {
      if (busy) return;
      if (flow) { await submitFlow(); return; }
      clearError();
      const phone = fieldsEl.querySelector('#lf-phone').value.trim();
      const password = fieldsEl.querySelector('#lf-password').value;

      try {
        if (mode === 'login') {
          if (!phone || !password) { showError('Enter your phone number and password.'); return; }
          if (api.online) { await viaApi(() => remoteLogin({ phone, password, role })); return; }
          const account = store.findAccount(phone);
          if (!account) { showError('No account found with this phone number. Create one first.'); return; }
          if (account.role && account.role !== role) {
            showError(tf('This number is registered as a {role}. Choose "{role}" above to log in.', { role: t(ROLE_LABEL[account.role] || account.role) }));
            return;
          }
          setBusy(true);
          const ok = await verifyPassword(password, account.passwordHash ?? account.password);
          if (!ok) { setBusy(false); showError('Incorrect password. Try again.'); return; }
          // Accounts made before hashing existed stored the password as typed — upgrade on first login.
          if (!account.passwordHash) store.updateAccount(account.phone, { passwordHash: await hashPassword(password), password: undefined });
          setBusy(false);
          doLogin(account);
          return;
        }

        const fullName = fieldsEl.querySelector('#lf-name').value.trim().replace(/\s+/g, ' ');
        const password2 = fieldsEl.querySelector('#lf-password2').value;
        if (!fullName || !phone || !password || !password2) { showError('Please fill in every field.'); return; }
        if (fullName.length < 2 || fullName.length > 60) { showError('Enter your full name (2–60 characters).'); return; }
        if (!isValidIndianMobile(phone)) { showError('Enter a valid 10-digit mobile number (starting 6–9).'); return; }
        if (password.length < 6) { showError('Password must be at least 6 characters.'); return; }
        if (password.length > 128) { showError('Password must be 128 characters or fewer.'); return; }
        if (password !== password2) { showError('Passwords do not match.'); return; }
        if (api.online && api.policyRequired && !fieldsEl.querySelector('#lf-policy')?.checked) { showError('Tick the box to accept the privacy notice and terms.'); return; }
        if (!api.online && store.findAccount(phone)) { showError('An account with this phone number already exists. Log in instead.'); return; }

        const base = role === 'farmer' ? D.DEFAULT_FARMER : role === 'fpo_operator' ? D.DEFAULT_FPO_OPERATOR : D.DEFAULT_BUYER;
        const clip = (v, max) => String(v || '').trim().slice(0, max);
        const location = clip(fieldsEl.querySelector('#lf-location').value, 80) || base.location;
        const extra = role === 'buyer' ? { company: clip(fieldsEl.querySelector('#lf-company')?.value, 80) || base.company }
          : role === 'fpo_operator' ? { fpo: clip(fieldsEl.querySelector('#lf-fpo')?.value, 80) || base.fpo }
          : {};
        const weatherPatch = liveWeather != null ? { weather: liveWeather } : {};
        if (api.online) {
          const body = {
            role, fullName, phone, password, location, language: store.get().language, ...weatherPatch,
            ...(api.policyRequired ? { acceptPolicy: api.policyVersion } : {}),
            ...(role === 'buyer' ? { company: extra.company } : {}), ...(role === 'fpo_operator' ? { fpo: extra.fpo } : {}),
          };
          if (api.otpRequired) { await beginCodeStep('signup', phone, body); return; }      // the code comes first; the account is made after it
          await viaApi(() => remoteRegister(body));
          return;
        }
        setBusy(true);
        const passwordHash = await hashPassword(password);
        const account = { ...base, ...extra, fullName, name: fullName.split(' ')[0], phone, location, passwordHash, ...weatherPatch };
        store.createAccount(account);
        setBusy(false);
        doLogin(account);
      } catch (err) {
        console.error('Sign-in failed', err);
        setBusy(false);
        showError('Something went wrong while signing in. Please try again.');
      }
    });

    demoBtn.addEventListener('click', async () => {
      if (busy) return;
      if (api.online) {
        const b = role === 'farmer' ? D.DEFAULT_FARMER : role === 'fpo_operator' ? D.DEFAULT_FPO_OPERATOR : D.DEFAULT_BUYER;
        await viaApi(() => remoteLogin({ phone: b.phone, password: 'demo123', role }));
        return;
      }
      try {
        setBusy(true);
        const base = role === 'farmer' ? D.DEFAULT_FARMER : role === 'fpo_operator' ? D.DEFAULT_FPO_OPERATOR : D.DEFAULT_BUYER;
        const account = await ensureAccount(base, 'demo123');
        setBusy(false);
        doLogin(account);
      } catch (err) {
        console.error('Demo sign-in failed', err);
        setBusy(false);
        showError('Could not start the demo account. Please try again.');
      }
    });

    fieldsEl.innerHTML = fieldsHtml();
    styleButtons();
    wireExtras();
  }

  return { html, mount };
}
