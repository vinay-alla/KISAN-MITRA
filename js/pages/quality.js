// @ts-check
// The quality page.
import { api } from '../api.js';
import * as D from '../data.js';
import { t, tf } from '../i18n.js';
import { icon } from '../icons.js';
import { QUALITY_FACTORS, gradeQualityFactors, overallGradeFrom } from '../logic.js';
import { isRemote } from '../remote.js';
import { toast } from '../ui.js';
import { esc } from '../util.js';
import { card, compactImageDataUrl, pageWrap, readAsDataUrl, sectionHead, uploadBox, wireUpload } from './shared.js';
import { errorHtml } from './states.js';
import { productionMode } from '../production.js';

/* ---------------- QUALITY GRADING ---------------- */

function qualityFactorRowHtml(f) {
  const pass = f.status === 'pass';
  return `
    <div class="flex items-start justify-between gap-3 py-2.5 border-b border-border last:border-0">
      <div class="flex items-start gap-2.5 min-w-0">
        <div class="w-8 h-8 rounded-full ${pass ? 'bg-primary/10 text-primary' : 'bg-accent/20 text-accent-foreground'} flex items-center justify-center shrink-0">${icon(f.icon, 'w-4 h-4')}</div>
        <div class="min-w-0">
          <div class="text-sm font-semibold">${t(f.label)}</div>
          <div class="text-xs text-muted-foreground mt-0.5">${t(pass ? f.passNote : f.warnNote)}</div>
        </div>
      </div>
      <span class="inline-flex items-center gap-1 text-[10px] font-bold px-2 py-1 rounded-full shrink-0 ${pass ? 'bg-primary/10 text-primary' : 'bg-accent/20 text-accent-foreground'}">${icon(pass ? 'check' : 'alert', 'w-3 h-3')}${f.score}%</span>
    </div>`;
}

export function renderQualityCheck() {
  const html = pageWrap(`
    ${sectionHead('Quality Grading', 'AI visual pre-grading across 6 compliance checks — colour, size, shape, defects, maturity &amp; disease/pest damage')}
    <div class="px-4 md:px-6" id="qc-upload-area">
      ${uploadBox('qc-file', t('Upload Produce Image'), t('Click to upload or take a photo — supports JPG, PNG up to 10MB'))}
    </div>
    <div class="px-4 md:px-6 mt-4" id="qc-result-area"></div>
    <div class="px-4 md:px-6 mt-6">
      ${card(`
        <h3 class="font-bold mb-2">${icon('camera', 'w-4 h-4 inline mr-1')} ${t('Tips for Better Grading')}</h3>
        <ul class="space-y-1.5 text-sm text-muted-foreground">
          ${D.PEST_TIPS.map((tip) => `<li class="flex gap-2"><span class="text-primary">•</span>${t(tip)}</li>`).join('')}
        </ul>
      `)}
    </div>
  `);

  function mount(root) {
    const uploadArea = root.querySelector('#qc-upload-area');
    const resultArea = root.querySelector('#qc-result-area');
    const input = wireUpload(uploadArea, 'qc-file');
    input.addEventListener('change', async () => {
      const file = input.files[0];
      if (!file) return;
      if (!file.type.startsWith('image/')) { toast('Please choose an image file.', { tone: 'error', icon: 'camera' }); return; }
      const dataUrl = await readAsDataUrl(file);
      resultArea.innerHTML = `
        <div class="card p-4">
          <img src="${dataUrl}" class="w-full max-h-64 object-cover rounded-xl mb-4" />
          <div class="flex items-center gap-2 text-primary font-semibold text-sm">
            <span class="spinner inline-block w-4 h-4 border-2 border-primary border-t-transparent rounded-full"></span>
            ${t('Grading produce quality...')}
          </div>
        </div>`;
      // Real vision grading when the server has AI enabled; otherwise the labelled demo simulation.
      let factors;
      let aiNote = '';
      let source = 'sim';
      if (isRemote() && api.ai) {
        try {
          const image = await compactImageDataUrl(file, 1000, 0.8);
          if (!image) throw new Error(t('That photo is too large to analyse. Try a smaller one.'));
          const r = await api.post('api/ai/grade', { image });
          factors = QUALITY_FACTORS.map((f) => {
            const x = r.factors[f.key];
            return { ...f, score: x.score, status: x.score >= 85 ? 'pass' : 'warn', passNote: esc(x.reason), warnNote: esc(x.reason) };
          });
          aiNote = r.summary || '';
          source = 'ai';
        } catch (e) {
          if (e.code === 'not_produce' || e.code === 'ai_quota') {
            resultArea.innerHTML = `<div class="card p-4"><img src="${dataUrl}" class="w-full max-h-64 object-cover rounded-xl mb-4" />${errorHtml(e.message, { retry: false })}</div>`;
            return;
          }
          if (productionMode()) { resultArea.innerHTML = errorHtml(e.message || t('AI grading failed'), { retry: false }); return; }
          toast(tf('{message} Showing the demo estimate instead.', { message: e.message || t('AI grading failed') }), { tone: 'error', icon: 'alert' });
        }
      }
      if (!factors && productionMode()) {       // a simulated grade is for the demo only: here someone could sell on it
        resultArea.innerHTML = errorHtml(t('Photo grading is switched off on this server.'), { retry: false });
        return;
      }
      if (!factors) {
        await new Promise((r) => setTimeout(r, 900));
        factors = gradeQualityFactors(file);
      }
      {
        const grade = overallGradeFrom(factors);
        const passCount = factors.filter((f) => f.status === 'pass').length;
        resultArea.innerHTML = `
          <div class="card p-4">
            <img src="${dataUrl}" class="w-full max-h-64 object-cover rounded-xl mb-4" />
            <div class="flex items-center gap-4 mb-1">
              <div class="w-16 h-16 rounded-2xl bg-primary text-primary-foreground flex items-center justify-center text-xs font-extrabold text-center px-1">${grade}</div>
              <div>
                <div class="font-extrabold text-lg">${grade}</div>
                <div class="text-sm text-muted-foreground">${passCount}/${factors.length} ${t('checks passed')}</div>
              </div>
            </div>
            <div class="inline-flex items-center gap-1 text-[10px] font-bold px-2 py-1 rounded-full mt-3 ${source === 'ai' ? 'bg-primary/10 text-primary' : 'bg-muted text-muted-foreground'}">${icon(source === 'ai' ? 'zap' : 'info', 'w-3 h-3')}${source === 'ai' ? t('Graded by Claude from your photo') : t('Demo estimate — not from image analysis')}</div>
            ${aiNote ? `<p class="text-sm mt-2">${esc(aiNote)}</p>` : ''}
            <div class="text-[10px] font-bold text-muted-foreground uppercase tracking-wide mt-4 mb-1">${t('AI Compliance Breakdown')}</div>
            <div>
              ${factors.map(qualityFactorRowHtml).join('')}
            </div>
            <p class="text-xs text-muted-foreground mt-4 mb-3">${t('This grade qualifies your lot for premium buyers. Attach this result when creating a new lot to speed up buyer matching.')}</p>
            <a href="#/lots" class="w-full inline-flex items-center justify-center border border-primary text-primary font-bold py-2.5 rounded-xl hover:bg-primary-light transition">${t('Create Lot with This Grade')}</a>
          </div>`;
        toast('Grading complete', { tone: 'success', icon: 'checkCircle' });
      }
    });
  }

  return { html, mount };
}
