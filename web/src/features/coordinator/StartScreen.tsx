import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { Alert } from '@/components/ui/alert';
import { NativeSelect, NativeSelectOption } from '@/components/ui/native-select';
import { ArrowUpRight, Boxes, PackageCheck, Route } from 'lucide-react';
import { BrandHome } from '../../ui/BrandHome';
import { WorkspaceBack } from '../../ui/WorkspaceBack';
import { pushWorkspaceEntry } from '../../ui/workspaceHistory';
import { useEffect, useRef, useState, type ReactNode } from 'react';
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
  visible?: boolean;
  beforeCreate?: () => boolean;
  onBack: () => void;
  onHome: () => void;
  roundSwitcher?: ReactNode;
  onSessionCreated: (session: TabSession, resource: ResourceKind) => void;
}

type SetupMode = 'examples' | 'design_v1' | 'design_v3_kits' | 'demo' | 'custom';

function setupMode(value: string | null): SetupMode {
  return value === 'examples' || value === 'design_v1' || value === 'design_v3_kits' || value === 'demo' ? value : 'custom';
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
  beforeCreate,
  onBack,
  onHome,
  visible = true,
  roundSwitcher,
}: StartScreenProps) {
  const { t } = useLocale();
  const [mode, setMode] = useState(() => setupMode(new URLSearchParams(location.search).get('setup')));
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
    setCustomResource(activeResource);
    setPendingDraft(null);
    setErrorMsg(null);
  }, [activeResource]);

  const reviewRef = useRef<HTMLDivElement>(null);
  const focusReview = useRef(false);

  function selectMode(next: SetupMode) {
    if (next === mode) return;
    const url = new URL(location.href);
    if (next === 'custom') url.searchParams.delete('setup');
    else url.searchParams.set('setup', next);
    pushWorkspaceEntry(url);
    setMode(next);
    focusReview.current = next !== 'custom' && next !== 'examples';
    setPendingDraft(null);
    setErrorMsg(null);
  }

  useEffect(() => {
    const restore = () => {
      setMode(setupMode(new URLSearchParams(location.search).get('setup')));
      setPendingDraft(null);
      setErrorMsg(null);
    };
    window.addEventListener('workspacepopstate', restore);
    return () => window.removeEventListener('workspacepopstate', restore);
  }, []);

  useEffect(() => {
    if (visible) setMode(setupMode(new URLSearchParams(location.search).get('setup')));
  }, [visible]);

  useEffect(() => {
    if (!focusReview.current) return;
    focusReview.current = false;
    reviewRef.current?.focus({ preventScroll: true });
  }, [mode]);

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
      setPendingDraft(null);
      onSessionCreated({
        roundId: created.roundId,
        token: draft.coordinatorToken,
        role: 'coordinator',
        expiresAt: created.expiresAt,
        volunteerLinks: draft.volunteerLinks,
      }, mode === 'design_v3_kits' || (mode === 'custom' && customResource === 'hygiene_kits')
        ? 'hygiene_kits' : 'blankets');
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
    if (mode === 'examples') return;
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
    if (beforeCreate?.() !== false) await executeCreate(draft);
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

  if (!visible) return null;

  return (
    <div className="setup-page">
      <header className="application-masthead">
        <div><WorkspaceBack onBack={onBack} /><BrandHome onHome={onHome} /></div>
        <LanguageSwitch />
      </header>
      <main className="page-shell round-setup">
        <div className="setup-heading">
          <h1 id="setup-heading" tabIndex={-1}>{t('site.setup')}</h1>
          <p>{t('site.disclosure')}</p>
        </div>
        {roundSwitcher}
        <nav className="setup-sections" aria-label={t('start.roundOptions')}>
          <button type="button" aria-pressed={mode === 'custom'} onClick={() => selectMode('custom')}>
            <Boxes size={19} aria-hidden="true" />{t('site.setup')}
          </button>
          <button type="button" aria-pressed={mode !== 'custom'} onClick={() => selectMode('examples')}>
            <Route size={19} aria-hidden="true" />{t('site.examples')}
          </button>
        </nav>
        <section className="card start-card" aria-labelledby="setup-heading">
        <Tabs
          className={mode === 'custom' ? 'relief-setup-layout setup-custom' : 'relief-setup-layout'}
          value={mode}
          activationMode="manual"
          onValueChange={(value) => selectMode(setupMode(value))}
        >
          {mode !== 'custom' && (
            <aside className="round-options" aria-labelledby="round-options-heading">
              <h2 id="round-options-heading">{t('site.examples')}</h2>
              <TabsList className="mode-tabs" aria-label={t('start.modeTablistLabel')}>
                <TabsTrigger value="design_v1" className="tab-btn">
                  <PackageCheck size={17} aria-hidden="true" />{t('start.tabDesignV1')}
                </TabsTrigger>
                <TabsTrigger value="demo" className="tab-btn">
                  <Route size={17} aria-hidden="true" />{t('start.tabDemo')}
                </TabsTrigger>
                <TabsTrigger value="design_v3_kits" className="tab-btn">
                  <PackageCheck size={17} aria-hidden="true" />{t('start.tabDesignV3Kits')}
                </TabsTrigger>
              </TabsList>
            </aside>
          )}
          <TabsContent value={mode} className="relief-round-editor" tabIndex={-1}
            {...(mode === 'custom' || mode === 'examples'
              ? { role: 'region', 'aria-labelledby': 'setup-heading' }
              : {})}
          >
          <div ref={reviewRef} tabIndex={-1} className="setup-review">
            {mode !== 'custom' && mode !== 'examples' && <h2 className="scenario-review-title">{t('site.review')}</h2>}
            {mode === 'examples' && <p className="setup-choose">{t('site.choose')}</p>}
            {mode === 'design_v1' ? (
              <div className="demo-summary">
                <h3>{t('v1.roundTitle')}</h3>
                <p>{t('start.designV1Desc')}</p>
              </div>
            ) : mode === 'design_v3_kits' ? (
              <div className="demo-summary">
                <h3>{t('v3.resource.hygiene_kits')}</h3>
                <p>{t('start.designV3KitsDesc')}</p>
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
            ) : mode === 'custom' ? (
              <div className="custom-setup">
                <h2>{t('start.inventoryHeading')}</h2>
                <div className="relief-inventory-grid">
                <div className="field-row">
                  <label htmlFor="custom-resource">{t('start.resourceTypeLabel')}</label>
                  <NativeSelect
                    id="custom-resource"
                    value={customResource}
                    onChange={(e) => {
                      const resource = e.target.value as ResourceKind;
                      setCustomResource(resource);
                      onSwitchResource?.(resource);
                      setPendingDraft(null);
                    }}
                  >
                    <NativeSelectOption value="blankets">{t('v3.resource.blankets')}</NativeSelectOption>
                    <NativeSelectOption value="hygiene_kits">{t('v3.resource.hygiene_kits')}</NativeSelectOption>
                  </NativeSelect>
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
                          spellCheck={false}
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
                        <NativeSelect
                          value={site.priority}
                          onChange={(e) => updateSite(idx, { priority: Number(e.target.value) })}
                          aria-label={t('start.sitePriorityAria', { index: idx + 1 })}
                        >
                          <NativeSelectOption value={1}>{t('start.priority1')}</NativeSelectOption>
                          <NativeSelectOption value={2}>{t('start.priority2')}</NativeSelectOption>
                          <NativeSelectOption value={3}>{t('start.priority3')}</NativeSelectOption>
                        </NativeSelect>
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
                <details className="policy-editor">
                  <summary>{t('start.policyHeading')}</summary>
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
                </details>
              </div>
            ) : null}
            </div>

            {errorMsg && (
              <Alert className="alert alert-error" role="alert">{errorMsg}</Alert>
            )}

            {mode !== 'examples' && <div className="start-actions">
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
                <ArrowUpRight size={18} aria-hidden="true" />
              </button>
            </div>}
          </TabsContent>
        </Tabs>
        </section>
      </main>
    </div>
  );
}
