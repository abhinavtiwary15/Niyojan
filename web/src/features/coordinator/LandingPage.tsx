import { ArrowUpRight, Boxes, ClipboardCheck, Route, Truck, WifiOff } from 'lucide-react';
import type { MouseEvent } from 'react';
import { useLocale } from '../../i18n/locale';
import { BrandHome } from '../../ui/BrandHome';
import { LanguageSwitch } from '../../ui/LanguageSwitch';
import { ReliefScene } from './ReliefScene';
import './publicSite.css';

const workflow = [
  { icon: Boxes, steps: ['record', 'needs'] },
  { icon: Truck, steps: ['allocate', 'dispatch'] },
  { icon: ClipboardCheck, steps: ['adapt', 'reconcile'] },
] as const;

export function LandingPage({ onSetup, onHome, onOpenOrgWorkspace }: { onSetup: (examples?: boolean) => void; onHome: () => void; onOpenOrgWorkspace: () => void }) {
  const { t } = useLocale();
  function openSetup(event: MouseEvent<HTMLAnchorElement>, examples: boolean) {
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    onSetup(examples);
  }

  function jumpTo(event: MouseEvent<HTMLAnchorElement>, section: string) {
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    const target = document.getElementById(section);
    target?.focus({ preventScroll: true });
    target?.scrollIntoView({ behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth' });
  }

  return (
    <div className="public-site" id="site-top">
      <a className="skip-link" href="#start-heading" onClick={(event) => jumpTo(event, 'start-heading')}>{t('v1.skipToContent')}</a>
      <header className="public-masthead">
        <div className="site-wrap">
          <BrandHome onHome={onHome} />
          <nav aria-label={t('site.home')}>
            <a href="#workflow" onClick={(event) => jumpTo(event, 'workflow')}>{t('start.workflowTitle')}</a>
            <a href="#field" onClick={(event) => jumpTo(event, 'field')}>{t('site.capabilities')}</a>
          </nav>
          <LanguageSwitch />
        </div>
      </header>
      <main>
        <section className="public-hero">
          <div className="site-wrap public-hero-grid">
            <div className="public-hero-copy">
              <h1 id="start-heading" tabIndex={-1}>{t('start.reliefHeading')}</h1>
              <p>{t('start.reliefSubtitle')}</p>
              <div className="relief-hero-actions">
                <a className="btn relief-start-btn" href="?screen=setup" onClick={(event) => openSetup(event, false)}>
                  {t('start.reliefAction')} <ArrowUpRight size={18} aria-hidden="true" />
                </a>
                <a className="btn relief-demo-btn" href="?screen=setup&setup=examples" onClick={(event) => openSetup(event, true)}>
                  {t('start.exploreDemo')}
                </a>
                <button type="button" className="btn relief-demo-btn" onClick={onOpenOrgWorkspace}>
                  {t('org.entryBtn')}
                </button>
              </div>
            </div>
            <ReliefScene />
          </div>
        </section>
        <section className="public-workflow" id="workflow" tabIndex={-1} aria-labelledby="workflow-heading">
          <div className="site-wrap public-workflow-grid">
            <div>
              <h2 id="workflow-heading">{t('start.workflowTitle')}</h2>
              <p>{t('site.workflowIntro')}</p>
            </div>
            <ol className="public-steps" role="list">
              {workflow.map(({ icon: Icon, steps: [first, second] }) => (
                <li key={first}>
                  <span className="public-step-icon"><Icon size={24} aria-hidden="true" /></span>
                  <p><strong>{t(`start.workflow.${first}`)}</strong><span>{t(`start.workflow.${second}`)}</span></p>
                </li>
              ))}
            </ol>
          </div>
        </section>
        <section className="public-field" id="field" tabIndex={-1} aria-labelledby="field-heading">
          <div className="site-wrap public-field-grid">
            <div>
              <h2 id="field-heading">{t('start.capabilitiesTitle')}</h2>
              <p>{t('site.revision')}</p>
              <a className="btn relief-start-btn" href="?screen=setup&setup=examples" onClick={(event) => openSetup(event, true)}>
                {t('start.exploreDemo')} <ArrowUpRight size={18} aria-hidden="true" />
              </a>
            </div>
            <div className="public-field-details">
              <div className="field-feature"><WifiOff size={30} aria-hidden="true" /><p>{t('start.capability.handoff')}</p></div>
              <div className="field-feature"><Route size={25} aria-hidden="true" /><p>{t('start.capability.allocation')}</p></div>
              <div className="field-feature"><ClipboardCheck size={25} aria-hidden="true" /><p>{t('start.capability.ledger')}</p></div>
            </div>
          </div>
        </section>
      </main>
      <footer className="public-footer">
        <div className="site-wrap">
          <BrandHome onHome={onHome} />
          <p>{t('site.disclosure')}</p>
          <a href="/privacy.html">{t('site.privacy')}</a>
          <a href="#site-top" onClick={(event) => jumpTo(event, 'site-top')}>{t('site.top')}</a>
        </div>
      </footer>
    </div>
  );
}
