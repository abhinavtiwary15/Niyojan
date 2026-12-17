import { useEffect, useState } from 'react';
import { prepareCreateDraft, type PendingCreateDraft, type TabSession } from '../../api/auth';
import { ApiError, apiClient } from '../../api/client';
import type { PolicyInput, SiteInput } from '../../api/types';
import { getApiErrorMessage } from '../../i18n/errors';
import { useLocale } from '../../i18n/locale';
import { LanguageSwitch } from '../../ui/LanguageSwitch';
import type { ResourceKind } from '../../ui/format';

interface StartScreenProps {
  activeResource?: ResourceKind;
  onSwitchResource?: (resource: ResourceKind) => void;
  onSessionCreated: (session: TabSession) => void;
}

const SITE_CODE_RE = /^[A-Z][A-Z0-9]{0,7}$/;

const DEFAULT_CUSTOM_SITES: SiteInput[] = [
  { site: 'A', need: 10, minimum: 5, priority: 1 },
  { site: 'B', need: 15, minimum: 10, priority: 2 },
];

export function StartScreen({
  activeResource = 'blankets',
  onSwitchResource,
  onSessionCreated,
}: StartScreenProps) {
  const { t } = useLocale();
  const [mode, setMode] = useState<'design_v1' | 'design_v3_kits' | 'demo' | 'custom'>(() =>
    activeResource === 'hygiene_kits' ? 'design_v3_kits' : 'demo',
  );
  const [customResource, setCustomResource] = useState<ResourceKind>(activeResource);
  const [received, setReceived] = useState<string>('30');
  const [capacityInput, setCapacityInput] = useState<string>('');
  const [weight1, setWeight1] = useState<string>('3');
  const [weight2, setWeight2] = useState<string>('2');
  const [weight3, setWeight3] = useState<string>('1');
  const [sites, setSites] = useState<SiteInput[]>(DEFAULT_CUSTOM_SITES);
  const [pendingDraft, setPendingDraft] = useState<PendingCreateDraft | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    setMode(activeResource === 'hygiene_kits' ? 'design_v3_kits' : 'demo');
    setCustomResource(activeResource);
    setPendingDraft(null);
  }, [activeResource]);

  const validateCustom = ():
    | { valid: true; receivedNum: number; policy?: PolicyInput }
    | { valid: false; message: string } => {
    const rec = Number(received);
    if (!Number.isInteger(rec) || rec < 0 || rec > 9999) {
      return { valid: false, message: t('start.err.receivedRange') };
    }
    const trimmedCap = capacityInput.trim();
    let parsedCap: number | null = null;
    if (trimmedCap.length > 0) {
      const capNum = Number(trimmedCap);
      if (!Number.isInteger(capNum) || capNum < 1 || capNum > 9999) {
        return { valid: false, message: t('start.err.capacityRange') };
      }
      parsedCap = capNum;
    }
    const w1 = Number(weight1);
    const w2 = Number(weight2);
    const w3 = Number(weight3);
    if (!Number.isInteger(w1) || w1 < 1 || w1 > 100) {
      return { valid: false, message: t('start.err.weightRange', { priority: 1 }) };
    }
    if (!Number.isInteger(w2) || w2 < 1 || w2 > 100) {
      return { valid: false, message: t('start.err.weightRange', { priority: 2 }) };
    }
    if (!Number.isInteger(w3) || w3 < 1 || w3 > 100) {
      return { valid: false, message: t('start.err.weightRange', { priority: 3 }) };
    }
    if (sites.length < 1 || sites.length > 12) {
      return { valid: false, message: t('start.err.sitesRange') };
    }
    const seen = new Set<string>();
    for (const s of sites) {
      const code = s.site.trim().toUpperCase();
      if (!SITE_CODE_RE.test(code)) {
        return {
          valid: false,
          message: t('start.err.siteCode', { site: s.site }),
        };
      }
      if (seen.has(code)) {
        return { valid: false, message: t('start.err.duplicateSite', { site: code }) };
      }
      seen.add(code);
      if (!Number.isInteger(s.need) || s.need < 0 || s.need > 9999) {
        return { valid: false, message: t('start.err.siteNeed', { site: code }) };
      }
      if (!Number.isInteger(s.minimum) || s.minimum < 1 || s.minimum > 9999) {
        return { valid: false, message: t('start.err.siteMin', { site: code }) };
      }
      if (!Number.isInteger(s.priority) || s.priority < 1 || s.priority > 3) {
        return { valid: false, message: t('start.err.sitePriority', { site: code }) };
      }
    }
    const hasCustomPolicy = parsedCap !== null || w1 !== 3 || w2 !== 2 || w3 !== 1;
    const policy: PolicyInput | undefined = hasCustomPolicy
      ? {
          capacity: parsedCap,
          weights: { 1: w1, 2: w2, 3: w3 },
        }
      : undefined;
    return { valid: true, receivedNum: rec, policy };
  };

  const executeCreate = async (draft: PendingCreateDraft) => {
    setIsSubmitting(true);
    setErrorMsg(null);
    try {
      const created = await apiClient.createRound(draft.request);
      onSessionCreated({
        roundId: created.roundId,
        token: draft.coordinatorToken,
        role: 'coordinator',
        expiresAt: created.expiresAt,
        volunteerLinks: draft.volunteerLinks,
      });
    } catch (err) {
      if (err instanceof ApiError) {
        const msg = getApiErrorMessage(err, t);
        setErrorMsg(`${msg}${err.requestId ? ` (${err.requestId})` : ''}`);
      } else {
        setErrorMsg(t('start.err.createFailed'));
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleStart = async () => {
    setErrorMsg(null);
    let draft = pendingDraft;
    if (!draft) {
      if (mode === 'design_v1') {
        draft = await prepareCreateDraft({ mode: 'design_v1' });
      } else if (mode === 'design_v3_kits') {
        draft = await prepareCreateDraft({
          mode: 'design_v3_kits',
        } as unknown as Parameters<typeof prepareCreateDraft>[0]);
      } else if (mode === 'demo') {
        draft = await prepareCreateDraft({ mode: 'demo' });
      } else {
        const check = validateCustom();
        if (!check.valid) {
          setErrorMsg(check.message);
          return;
        }
        const normalizedSites = sites.map((s) => ({
          ...s,
          site: s.site.trim().toUpperCase(),
        }));
        draft = await prepareCreateDraft({
          mode: 'custom',
          received: check.receivedNum,
          sites: normalizedSites,
          ...(check.policy ? { policy: check.policy } : {}),
          ...(customResource === 'hygiene_kits' ? { resourceType: 'hygiene_kits' } : {}),
        } as Parameters<typeof prepareCreateDraft>[0]);
      }
      setPendingDraft(draft);
    }
    await executeCreate(draft);
  };

  const updateSite = (index: number, patch: Partial<SiteInput>) => {
    setPendingDraft(null);
    setSites((prev) => prev.map((item, i) => (i === index ? { ...item, ...patch } : item)));
  };

  const addSite = () => {
    if (sites.length >= 12) return;
    setPendingDraft(null);
    const nextLetter = String.fromCharCode(65 + sites.length);
    setSites((prev) => [...prev, { site: nextLetter, need: 10, minimum: 5, priority: 2 }]);
  };

  const removeSite = (index: number) => {
    if (sites.length <= 1) return;
    setPendingDraft(null);
    setSites((prev) => prev.filter((_, i) => i !== index));
  };

  return (
    <main className="page-shell">
      <header className="top-bar">
        <div className="top-bar-main">
          <div className="brand-group">
            <h1 className="brand-title">{t('brand.title')}</h1>
            <span className="badge badge-sim">{t('badge.simulated')}</span>
          </div>
          <div className="top-bar-actions">
            {onSwitchResource && (
              <label className="v3-resource-control">
                <span>{t('v3.resourceLabel')}</span>
                <select
                  className="v3-resource-select"
                  value={activeResource}
                  onChange={(e) => onSwitchResource(e.target.value as ResourceKind)}
                >
                  <option value="blankets">{t('v3.resource.blankets')}</option>
                  <option value="hygiene_kits">{t('v3.resource.hygiene_kits')}</option>
                </select>
              </label>
            )}
            <LanguageSwitch />
          </div>
        </div>
        <div className="top-bar-meta">
          <span>
            <strong>{t('topbar.sessionLabel')}</strong> {t('topbar.sessionNote')}
          </span>
        </div>
      </header>

      <section className="card start-card" aria-labelledby="start-heading">
        <h2 id="start-heading">{t('start.heading')}</h2>
        <p className="muted">{t('start.subtitle')}</p>

        <div className="mode-tabs" role="tablist" aria-label={t('start.modeTablistLabel')}>
          <button
            type="button"
            role="tab"
            aria-selected={mode === 'design_v1'}
            className={`tab-btn ${mode === 'design_v1' ? 'active' : ''}`}
            onClick={() => {
              setMode('design_v1');
              setPendingDraft(null);
              setErrorMsg(null);
            }}
          >
            {t('start.tabDesignV1')}
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={mode === 'design_v3_kits'}
            className={`tab-btn ${mode === 'design_v3_kits' ? 'active' : ''}`}
            onClick={() => {
              setMode('design_v3_kits');
              setPendingDraft(null);
              setErrorMsg(null);
            }}
          >
            {t('start.tabDesignV3Kits')}
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={mode === 'demo'}
            className={`tab-btn ${mode === 'demo' ? 'active' : ''}`}
            onClick={() => {
              setMode('demo');
              setPendingDraft(null);
              setErrorMsg(null);
            }}
          >
            {t('start.tabDemo')}
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={mode === 'custom'}
            className={`tab-btn ${mode === 'custom' ? 'active' : ''}`}
            onClick={() => {
              setMode('custom');
              setPendingDraft(null);
              setErrorMsg(null);
            }}
          >
            {t('start.tabCustom')}
          </button>
        </div>

        {mode === 'design_v1' ? (
          <div className="demo-summary">
            <p>
              <strong>{t('start.demoHub')}</strong> {t('start.demoHubDesc')}
            </p>
            <p className="muted">{t('start.designV1Desc')}</p>
          </div>
        ) : mode === 'design_v3_kits' ? (
          <div className="demo-summary">
            <p>
              <strong>{t('start.demoHub')}</strong> {t('v3.resource.hygiene_kits')}
            </p>
            <p className="muted">{t('start.designV3KitsDesc')}</p>
          </div>
        ) : mode === 'demo' ? (
          <div className="demo-summary">
            <p>
              <strong>{t('start.demoHub')}</strong> {t('start.demoHubDesc')}
            </p>
            <ul>
              <li>{t('start.demoSiteA')}</li>
              <li>{t('start.demoSiteB')}</li>
              <li>{t('start.demoSiteC')}</li>
            </ul>
          </div>
        ) : (
          <div className="custom-setup">
            <div className="field-row">
              <label htmlFor="custom-resource">{t('start.resourceTypeLabel')}</label>
              <select
                id="custom-resource"
                value={customResource}
                onChange={(e) => {
                  setCustomResource(e.target.value as ResourceKind);
                  setPendingDraft(null);
                }}
              >
                <option value="blankets">{t('v3.resource.blankets')}</option>
                <option value="hygiene_kits">{t('v3.resource.hygiene_kits')}</option>
              </select>
            </div>
            <div className="field-row">
              <label htmlFor="custom-received">{t('start.receivedLabel')}</label>
              <input
                id="custom-received"
                type="number"
                min={0}
                max={9999}
                value={received}
                onChange={(e) => {
                  setReceived(e.target.value);
                  setPendingDraft(null);
                }}
              />
            </div>

            <div className="policy-editor">
              <h3>{t('start.policyHeading')}</h3>
              <p className="muted">{t('start.policyHint')}</p>
              <div className="policy-grid">
                <label htmlFor="custom-capacity">
                  {t('start.capacityLabel')}
                  <input
                    id="custom-capacity"
                    type="number"
                    min={1}
                    max={9999}
                    placeholder={t('start.capacityPlaceholder')}
                    value={capacityInput}
                    onChange={(e) => {
                      setCapacityInput(e.target.value);
                      setPendingDraft(null);
                    }}
                  />
                </label>
                <label htmlFor="custom-weight-1">
                  {t('start.weight1Label')}
                  <input
                    id="custom-weight-1"
                    type="number"
                    min={1}
                    max={100}
                    value={weight1}
                    onChange={(e) => {
                      setWeight1(e.target.value);
                      setPendingDraft(null);
                    }}
                  />
                </label>
                <label htmlFor="custom-weight-2">
                  {t('start.weight2Label')}
                  <input
                    id="custom-weight-2"
                    type="number"
                    min={1}
                    max={100}
                    value={weight2}
                    onChange={(e) => {
                      setWeight2(e.target.value);
                      setPendingDraft(null);
                    }}
                  />
                </label>
                <label htmlFor="custom-weight-3">
                  {t('start.weight3Label')}
                  <input
                    id="custom-weight-3"
                    type="number"
                    min={1}
                    max={100}
                    value={weight3}
                    onChange={(e) => {
                      setWeight3(e.target.value);
                      setPendingDraft(null);
                    }}
                  />
                </label>
              </div>
              {(() => {
                const capTrim = capacityInput.trim();
                const capNum = capTrim.length > 0 ? Number(capTrim) : null;
                if (capNum === null || !Number.isInteger(capNum) || capNum < 1) return null;
                const blockedSites = sites
                  .filter((s) => s.minimum > capNum)
                  .map((s) => s.site.trim().toUpperCase() || '?');
                if (blockedSites.length === 0) return null;
                return (
                  <div className="alert alert-warn" role="status">
                    {t('start.warn.capacityBelowMin', {
                      capacity: capNum,
                      sites: blockedSites.join(', '),
                    })}
                  </div>
                );
              })()}
            </div>

            <div className="sites-editor">
              <div className="sites-editor-header">
                <h3>{t('start.sitesHeading', { count: sites.length })}</h3>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  onClick={addSite}
                  disabled={sites.length >= 12}
                >
                  {t('start.addSite')}
                </button>
              </div>
              {sites.map((site, idx) => (
                <div key={idx} className="site-input-row">
                  <label>
                    {t('start.codeLabel')}
                    <input
                      type="text"
                      maxLength={8}
                      value={site.site}
                      onChange={(e) => updateSite(idx, { site: e.target.value.toUpperCase() })}
                      aria-label={t('start.siteCodeAria', { index: idx + 1 })}
                    />
                  </label>
                  <label>
                    {t('start.needLabel')}
                    <input
                      type="number"
                      min={0}
                      max={9999}
                      value={site.need}
                      onChange={(e) => updateSite(idx, { need: Number(e.target.value) })}
                      aria-label={t('start.siteNeedAria', { index: idx + 1 })}
                    />
                  </label>
                  <label>
                    {t('start.minLabel')}
                    <input
                      type="number"
                      min={1}
                      max={9999}
                      value={site.minimum}
                      onChange={(e) => updateSite(idx, { minimum: Number(e.target.value) })}
                      aria-label={t('start.siteMinAria', { index: idx + 1 })}
                    />
                  </label>
                  <label>
                    {t('start.priorityLabel')}
                    <select
                      value={site.priority}
                      onChange={(e) => updateSite(idx, { priority: Number(e.target.value) })}
                      aria-label={t('start.sitePriorityAria', { index: idx + 1 })}
                    >
                      <option value={1}>{t('start.priority1')}</option>
                      <option value={2}>{t('start.priority2')}</option>
                      <option value={3}>{t('start.priority3')}</option>
                    </select>
                  </label>
                  <button
                    type="button"
                    className="btn btn-danger btn-sm"
                    onClick={() => removeSite(idx)}
                    disabled={sites.length <= 1}
                    aria-label={t('start.removeSiteAria', { site: site.site || idx + 1 })}
                  >
                    {t('start.removeBtn')}
                  </button>
                </div>
              ))}
            </div>
          </div>
        )}

        {errorMsg && (
          <div className="alert alert-error" role="alert">
            {errorMsg}
          </div>
        )}

        <div className="start-actions">
          <button
            type="button"
            className="btn btn-primary btn-lg"
            onClick={handleStart}
            disabled={isSubmitting}
          >
            {isSubmitting
              ? t('start.creatingBtn')
              : pendingDraft
                ? t('start.retryCreateBtn')
                : mode === 'design_v1'
                  ? t('start.startDesignV1Btn')
                  : mode === 'design_v3_kits'
                    ? t('start.startDesignV3KitsBtn')
                    : mode === 'demo'
                      ? t('start.startDemoBtn')
                      : t('start.startCustomBtn')}
          </button>
        </div>
      </section>
    </main>
  );
}
