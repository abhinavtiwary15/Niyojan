import { ArrowLeft, Mail } from 'lucide-react';
import operationsArtwork from '../assets/relief-supply-hub.svg';
import { BrandHome } from '../ui/BrandHome';
import './orgSignIn.css';
import { useEffect, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ApiError } from '../api/client';
import { formatApiErrorBanner } from '../i18n/errors';
import { useLocale } from '../i18n/locale';
import { LanguageSwitch } from '../ui/LanguageSwitch';
import {
  completeOrgEmailLinkSignIn,
  getOrgBearerToken,
  getSavedPendingEmail,
  hasPendingEmailSignInLink,
  isFirebaseConfigured,
  refreshOrgVerification,
  registerOrgWithPassword,
  resendOrgVerification,
  resetOrgPassword,
  sendOrgSignInEmailLink,
  signInOrgWithGoogle,
  signInOrgWithPassword,
  signInWithTestToken,
  signOutOrg,
  subscribeOrgAuthState,
  type OrgAuthUser,
} from './firebaseAuth';
import { OrgDispatchPanel } from './OrgDispatchPanel';
import { OrgHandoverPanel, type OrgWorkspaceTab } from './OrgHandoverPanel';
import { OrgInventoryPanel } from './OrgInventoryPanel';
import { OrgRequestsPanel, type TripPrefill } from './OrgRequestsPanel';
import { OrgTripsPanel } from './OrgTripsPanel';
import { orgClient } from './orgClient';
import { clearAllOrgOfflineHandoffs } from './orgOfflineHandoff';
import type { OrgMemberStatus, OrgRole } from './orgTypes';

interface OrgWorkspaceProps {
  onBackToDemo: () => void;
}

const ORG_ROLES: readonly OrgRole[] = [
  'organizer',
  'coordinator',
  'intake',
  'shelter',
  'volunteer',
];

export function OrgWorkspace({ onBackToDemo }: OrgWorkspaceProps) {
  const { t } = useLocale();
  const queryClient = useQueryClient();
  const firebaseReady = isFirebaseConfigured();

  const [user, setUser] = useState<OrgAuthUser | null>(null);
  const [authLoading, setAuthLoading] = useState(true);
  const [emailInput, setEmailInput] = useState(() => getSavedPendingEmail());
  const [authView, setAuthView] = useState<'options' | 'password' | 'register' | 'link'>('options');
  const [passwordEmail, setPasswordEmail] = useState('');
  const [authNotice, setAuthNotice] = useState<string | null>(null);
  const [linkSentTo, setLinkSentTo] = useState<string | null>(null);
  const [needsLinkEmail, setNeedsLinkEmail] = useState(false);
  const [testTokenInput, setTestTokenInput] = useState('');
  const [authError, setAuthError] = useState<string | null>(null);
  const [isSigningIn, setIsSigningIn] = useState(false);

  const [activeOrgId, setActiveOrgId] = useState<string | null>(null);
  const [activeOrgTab, setActiveOrgTab] = useState<OrgWorkspaceTab>('inventory');
  const [tripPrefill, setTripPrefill] = useState<TripPrefill | null>(null);
  const [newOrgName, setNewOrgName] = useState('');
  const [inviteTokenInput, setInviteTokenInput] = useState('');
  const [inviteEmail, setInviteEmail] = useState('');
  const [inviteRole, setInviteRole] = useState<OrgRole>('coordinator');
  const [inviteLocationIds, setInviteLocationIds] = useState('');
  const [inviteShelterId, setInviteShelterId] = useState('');
  const [createdInviteToken, setCreatedInviteToken] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);

  const createOrgKeyRef = useRef<{ name: string; key: string } | null>(null);
  const acceptInviteKeyRef = useRef<{ token: string; key: string } | null>(null);
  const createInviteKeyRef = useRef<{ orgId: string; email: string; role: OrgRole; key: string } | null>(null);
  const updateMemberKeyRef = useRef<Record<string, { sig: string; key: string }>>({});

  useEffect(() => {
    const unsub = subscribeOrgAuthState((nextUser) => {
      setUser(nextUser);
      setAuthLoading(false);
    });
    return unsub;
  }, []);

  useEffect(() => {
    if (!firebaseReady || !hasPendingEmailSignInLink()) return;
    setIsSigningIn(true);
    completeOrgEmailLinkSignIn()
      .then(() => {
        setNeedsLinkEmail(false);
        setAuthError(null);
      })
      .catch((err: unknown) => {
        if (err instanceof Error && err.message === 'EMAIL_REQUIRED_FOR_LINK') {
          setNeedsLinkEmail(true);
        } else {
          setAuthError(err instanceof Error ? err.message : t('org.err.signInFailed'));
        }
      })
      .finally(() => {
        setIsSigningIn(false);
      });
  }, [firebaseReady, t]);

  const workspacesQuery = useQuery({
    queryKey: ['org', user?.uid ?? 'anon', 'workspaces'],
    enabled: Boolean(user?.emailVerified),
    queryFn: async ({ signal }) => {
      const token = await getOrgBearerToken();
      if (!token) throw new ApiError({ status: 401, code: 'UNAUTHENTICATED', message: 'Not signed in' });
      return orgClient.listWorkspaces(token, signal);
    },
  });

  const workspaces = workspacesQuery.data?.workspaces ?? [];
  const activeWorkspace = workspaces.find((w) => w.orgId === activeOrgId) ?? workspaces[0] ?? null;
  const resolvedOrgId = activeWorkspace?.orgId ?? null;

  useEffect(() => {
    if (resolvedOrgId && resolvedOrgId !== activeOrgId) {
      setActiveOrgId(resolvedOrgId);
    }
  }, [resolvedOrgId, activeOrgId]);

  const canManageOrg =
    activeWorkspace?.role === 'organizer' || activeWorkspace?.role === 'coordinator';

  const membersQuery = useQuery({
    queryKey: ['org', user?.uid ?? 'anon', resolvedOrgId ?? 'none', 'members'],
    enabled: Boolean(user?.emailVerified && resolvedOrgId),
    queryFn: async ({ signal }) => {
      const token = await getOrgBearerToken();
      if (!token || !resolvedOrgId) {
        throw new ApiError({ status: 401, code: 'UNAUTHENTICATED', message: 'Not signed in' });
      }
      return orgClient.listMembers(token, resolvedOrgId, signal);
    },
  });

  const handleSwitchOrg = (nextOrgId: string) => {
    if (nextOrgId === activeOrgId) return;
    queryClient.removeQueries({ queryKey: ['org', user?.uid ?? 'anon', activeOrgId ?? 'none'] });
    clearAllOrgOfflineHandoffs();
    setCreatedInviteToken(null);
    setTripPrefill(null);
    setInviteEmail('');
    setInviteLocationIds('');
    setInviteShelterId('');
    setActionError(null);
    setStatusMessage(null);
    setActiveOrgId(nextOrgId);
  };

  const handleSignOut = async () => {
    await signOutOrg();
    setAuthError(null);
    setAuthNotice(null);
    setAuthView('options');
    clearAllOrgOfflineHandoffs();
    queryClient.removeQueries({ queryKey: ['org'] });
    setActiveOrgId(null);
    setCreatedInviteToken(null);
    setTripPrefill(null);
    setActionError(null);
    setStatusMessage(null);
  };

  const createWorkspaceMutation = useMutation({
    mutationFn: async (name: string) => {
      const token = await getOrgBearerToken();
      if (!token) throw new ApiError({ status: 401, code: 'UNAUTHENTICATED', message: 'Not signed in' });
      const existing = createOrgKeyRef.current;
      const key = existing && existing.name === name ? existing.key : crypto.randomUUID();
      createOrgKeyRef.current = { name, key };
      return orgClient.createWorkspace(token, { name }, key);
    },
    onSuccess: async (res) => {
      createOrgKeyRef.current = null;
      setNewOrgName('');
      setActionError(null);
      setStatusMessage(t('org.msg.created', { name: res.workspace.name }));
      await queryClient.invalidateQueries({ queryKey: ['org', user?.uid ?? 'anon', 'workspaces'] });
      setActiveOrgId(res.workspace.orgId);
    },
    onError: (err) => {
      if (err instanceof ApiError && !err.isUncertainOutcome) {
        createOrgKeyRef.current = null;
      }
      setActionError(formatApiErrorBanner(err, t, 'org.err.actionFailed'));
    },
  });

  const acceptInviteMutation = useMutation({
    mutationFn: async (inviteToken: string) => {
      const token = await getOrgBearerToken();
      if (!token) throw new ApiError({ status: 401, code: 'UNAUTHENTICATED', message: 'Not signed in' });
      const existing = acceptInviteKeyRef.current;
      const key = existing && existing.token === inviteToken ? existing.key : crypto.randomUUID();
      acceptInviteKeyRef.current = { token: inviteToken, key };
      return orgClient.acceptInvite(token, { inviteToken }, key);
    },
    onSuccess: async (res) => {
      acceptInviteKeyRef.current = null;
      setInviteTokenInput('');
      setActionError(null);
      setStatusMessage(t('org.msg.joined', { name: res.workspace.name }));
      await queryClient.invalidateQueries({ queryKey: ['org', user?.uid ?? 'anon', 'workspaces'] });
      setActiveOrgId(res.workspace.orgId);
    },
    onError: (err) => {
      if (err instanceof ApiError && !err.isUncertainOutcome) {
        acceptInviteKeyRef.current = null;
      }
      setActionError(formatApiErrorBanner(err, t, 'org.err.actionFailed'));
    },
  });

  const createInviteMutation = useMutation({
    mutationFn: async () => {
      const token = await getOrgBearerToken();
      if (!token || !resolvedOrgId) {
        throw new ApiError({ status: 401, code: 'UNAUTHENTICATED', message: 'Not signed in' });
      }
      const email = inviteEmail.trim();
      const existing = createInviteKeyRef.current;
      const key =
        existing &&
        existing.orgId === resolvedOrgId &&
        existing.email === email &&
        existing.role === inviteRole
          ? existing.key
          : crypto.randomUUID();
      createInviteKeyRef.current = { orgId: resolvedOrgId, email, role: inviteRole, key };
      const locs = inviteLocationIds
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean);
      return orgClient.createInvite(
        token,
        resolvedOrgId,
        {
          email,
          role: inviteRole,
          ...(locs.length > 0 ? { locationIds: locs } : {}),
          ...(inviteShelterId.trim() ? { shelterId: inviteShelterId.trim() } : {}),
        },
        key,
      );
    },
    onSuccess: (res) => {
      createInviteKeyRef.current = null;
      setInviteEmail('');
      setInviteLocationIds('');
      setInviteShelterId('');
      setActionError(null);
      setCreatedInviteToken(res.inviteToken);
      setStatusMessage(t('org.msg.invited', { email: res.invite.email }));
    },
    onError: (err) => {
      if (err instanceof ApiError && !err.isUncertainOutcome) {
        createInviteKeyRef.current = null;
      }
      setActionError(formatApiErrorBanner(err, t, 'org.err.actionFailed'));
    },
  });

  const updateMemberMutation = useMutation({
    mutationFn: async (vars: { uid: string; role?: OrgRole; status?: OrgMemberStatus }) => {
      const token = await getOrgBearerToken();
      if (!token || !resolvedOrgId) {
        throw new ApiError({ status: 401, code: 'UNAUTHENTICATED', message: 'Not signed in' });
      }
      const sig = JSON.stringify(vars);
      const existing = updateMemberKeyRef.current[vars.uid];
      const key = existing && existing.sig === sig ? existing.key : crypto.randomUUID();
      updateMemberKeyRef.current[vars.uid] = { sig, key };
      return orgClient.updateMember(
        token,
        resolvedOrgId,
        vars.uid,
        {
          ...(vars.role ? { role: vars.role } : {}),
          ...(vars.status ? { status: vars.status } : {}),
        },
        key,
      );
    },
    onSuccess: async (_member, vars) => {
      delete updateMemberKeyRef.current[vars.uid];
      setActionError(null);
      setStatusMessage(t('org.msg.memberUpdated'));
      await queryClient.invalidateQueries({
        queryKey: ['org', user?.uid ?? 'anon', resolvedOrgId ?? 'none', 'members'],
      });
    },
    onError: (err, vars) => {
      if (err instanceof ApiError && !err.isUncertainOutcome) {
        delete updateMemberKeyRef.current[vars.uid];
      }
      setActionError(formatApiErrorBanner(err, t, 'org.err.actionFailed'));
    },
  });

  const handleSendFirebaseLink = async (e: React.FormEvent) => {
    e.preventDefault();
    setAuthError(null);
    setIsSigningIn(true);
    try {
      if (needsLinkEmail) {
        await completeOrgEmailLinkSignIn(emailInput);
        setNeedsLinkEmail(false);
      } else {
        await sendOrgSignInEmailLink(emailInput);
        setLinkSentTo(emailInput.trim());
      }
    } catch (err) {
      setAuthError(err instanceof Error ? err.message : t('org.err.signInFailed'));
    } finally {
      setIsSigningIn(false);
    }
  };

  const runProviderAction = async (action: () => Promise<void>) => {
    setAuthError(null);
    setAuthNotice(null);
    setIsSigningIn(true);
    try {
      await action();
    } catch {
      setAuthError(t('org.providerError'));
    } finally {
      setIsSigningIn(false);
    }
  };

  const handlePasswordSubmit = (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const password = String(data.get('password') ?? '');
    const submitter = (event.nativeEvent as SubmitEvent).submitter as HTMLButtonElement | null;
    const action = submitter?.value ?? (authView === 'register' ? 'register' : 'sign-in');
    void runProviderAction(async () => {
      if (action === 'register') {
        await registerOrgWithPassword(passwordEmail, password);
        setAuthNotice(t('org.verificationSent'));
      } else if (action === 'reset') {
        await resetOrgPassword(passwordEmail);
        setAuthNotice(t('org.resetSent'));
      } else {
        await signInOrgWithPassword(passwordEmail, password);
      }
    });
  };

  const handleTestSignIn = (e: React.FormEvent) => {
    e.preventDefault();
    setAuthError(null);
    try {
      signInWithTestToken(testTokenInput);
      setTestTokenInput('');
    } catch (err) {
      setAuthError(err instanceof Error ? err.message : t('org.err.signInFailed'));
    }
  };

  return (
    <main className={firebaseReady && !user ? 'page-shell org-auth-page' : 'page-shell'}>
      <header className="top-bar">
        <div className="top-bar-main">
          <div className="brand-group">
            {firebaseReady && !user ? (
              <BrandHome onHome={onBackToDemo} />
            ) : (
              <>
                <h1 className="brand-title">{t('org.title')}</h1>
                <span className="badge badge-role">
                  {firebaseReady ? t('org.auth.firebaseBadge') : t('org.auth.testBadge')}
                </span>
              </>
            )}
          </div>
          <div className="top-bar-actions">
            <LanguageSwitch />
            <button type="button" className="btn btn-secondary btn-sm" onClick={onBackToDemo}>
              {t('org.backToDemoBtn')}
            </button>
            {user && (
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => void handleSignOut()}
              >
                {t('org.signOutBtn')}
              </button>
            )}
          </div>
        </div>
        {user && (
          <div className="top-bar-meta">
            <span>
              <strong>{t('org.signedInAs')}</strong> {user.email} ({user.uid})
            </span>
          </div>
        )}
      </header>

      <div className="sr-live" role="status" aria-live="polite">
        {statusMessage ?? ''}
      </div>

      {authLoading ? (
        <section className="card" aria-busy="true">
          <p className="muted">{t('org.loadingAuth')}</p>
        </section>
      ) : user?.mode === 'firebase' && !user.emailVerified ? (
        <section className="card" aria-labelledby="org-verification-heading">
          <h2 id="org-verification-heading">{t('org.verifyEmail')}</h2>
          <p>{t('org.verifyEmailHelp')}</p>
          {authNotice && <p role="status">{authNotice}</p>}
          {authError && <p role="alert">{authError}</p>}
          <div className="btn-row">
            <button type="button" className="btn btn-primary" disabled={isSigningIn} onClick={() => void runProviderAction(async () => {
              const updatedUser = await refreshOrgVerification();
              setUser(updatedUser);
              if (!updatedUser.emailVerified) setAuthNotice(t('org.verifyEmailHelp'));
            })}>{t('org.checkVerification')}</button>
            <button type="button" className="btn btn-secondary" disabled={isSigningIn} onClick={() => void runProviderAction(async () => {
              await resendOrgVerification();
              setAuthNotice(t('org.verificationSent'));
            })}>{t('org.resendVerification')}</button>
          </div>
        </section>
      ) : !user ? (
        <div className={firebaseReady ? 'org-auth-layout' : undefined}>
          <section className={firebaseReady ? 'org-auth-panel' : 'card'} aria-labelledby="org-signin-heading">
            {firebaseReady && authView !== 'options' && !needsLinkEmail && (
              <button type="button" className="org-auth-back" disabled={isSigningIn} onClick={() => {
                setAuthError(null);
                setAuthNotice(null);
                setAuthView('options');
              }}><ArrowLeft size={17} aria-hidden="true" />{t('org.backToMethods')}</button>
            )}
            <h2 id="org-signin-heading">
              {t(authView === 'register' ? 'org.createAccount' : 'org.signInHeading')}
            </h2>
            {!firebaseReady && <p className="muted">{t('org.signInSubtitle')}</p>}

            {authError && <div className="alert alert-error" role="alert">{authError}</div>}
            {authNotice && <p role="status">{authNotice}</p>}

            {firebaseReady ? (
              <>
                {needsLinkEmail || authView === 'link' ? (
                  <form onSubmit={(event) => void handleSendFirebaseLink(event)} className="org-auth-form">
                    <div className="field-row">
                      <label htmlFor="org-email-input">{t('org.emailLabel')}</label>
                      <input id="org-email-input" type="email" autoComplete="email" required
                        value={emailInput} onChange={(event) => setEmailInput(event.target.value)} />
                    </div>
                    {linkSentTo && <p role="status">{t('org.linkSentMsg', { email: linkSentTo })}</p>}
                    <button type="submit" className="btn btn-primary" disabled={isSigningIn}>
                      {t(needsLinkEmail ? 'org.completeLinkBtn' : 'org.sendLinkBtn')}
                    </button>
                  </form>
                ) : authView !== 'options' ? (
                  <form key={authView} onSubmit={handlePasswordSubmit} className="org-auth-form" aria-labelledby="org-signin-heading">
                    <div className="field-row">
                      <label htmlFor="org-password-email">{t('org.emailLabel')}</label>
                      <input id="org-password-email" type="email" autoComplete="username" required
                        value={passwordEmail} onChange={(event) => setPasswordEmail(event.target.value)} />
                    </div>
                    <div className="field-row">
                      <label htmlFor="org-password">{t('org.password')}</label>
                      <input id="org-password" name="password" type="password" required
                        autoComplete={authView === 'register' ? 'new-password' : 'current-password'} />
                    </div>
                    <button type="submit" className="btn btn-primary" value={authView === 'register' ? 'register' : 'sign-in'} disabled={isSigningIn}>
                      {t(authView === 'register' ? 'org.createAccount' : 'org.passwordSignIn')}
                    </button>
                    {authView === 'password' && (
                      <button type="submit" className="org-auth-link" value="reset" formNoValidate disabled={isSigningIn || !passwordEmail.trim()}>
                        {t('org.resetPassword')}
                      </button>
                    )}
                  </form>
                ) : (
                  <>
                    <div className="org-auth-methods">
                      <button type="button" className="btn btn-primary" disabled={isSigningIn} onClick={() => void runProviderAction(signInOrgWithGoogle)}>
                        {t('org.googleSignIn')}
                      </button>
                      <button type="button" className="btn btn-secondary" disabled={isSigningIn} onClick={() => { setAuthError(null); setAuthView('password'); }}>
                        {t('org.passwordSignIn')}
                      </button>
                      <button type="button" className="btn btn-secondary" disabled={isSigningIn} onClick={() => { setAuthError(null); setAuthView('link'); }}>
                        <Mail size={18} aria-hidden="true" />{t('org.emailLinkOption')}
                      </button>
                    </div>
                    <button type="button" className="org-auth-link org-auth-create" disabled={isSigningIn} onClick={() => { setAuthError(null); setAuthView('register'); }}>
                      {t('org.createAccount')}
                    </button>
                  </>
                )}
                <a className="org-auth-privacy" href="/privacy.html">{t('site.privacy')}</a>
              </>
            ) : (
            <form onSubmit={handleTestSignIn} className="custom-setup">
              <div className="alert alert-warn" role="status">
                {t('org.testModeNotice')}
              </div>
              <div className="field-row">
                <label htmlFor="org-test-token">{t('org.testTokenLabel')}</label>
                <input
                  id="org-test-token"
                  type="password"
                  required
                  value={testTokenInput}
                  onChange={(e) => setTestTokenInput(e.target.value)}
                  placeholder="eyJ..."
                />
              </div>
              <div className="btn-row">
                <button type="submit" className="btn btn-primary">
                  {t('org.testSignInBtn')}
                </button>
              </div>
            </form>
          )}
          </section>
          {firebaseReady && <img className="org-auth-art" src={operationsArtwork} alt="" width={640} height={440} />}
        </div>
      ) : (
        <>
          {actionError && (
            <div className="alert alert-error" role="alert">
              {actionError}
            </div>
          )}

          <section className="card" aria-labelledby="org-workspaces-heading">
            <div className="section-header">
              <h2 id="org-workspaces-heading">{t('org.workspacesHeading')}</h2>
              {workspaces.length > 1 && activeWorkspace && (
                <label className="v3-resource-control">
                  <span>{t('org.switchOrgLabel')}</span>
                  <select
                    className="v3-resource-select"
                    value={activeWorkspace.orgId}
                    onChange={(e) => handleSwitchOrg(e.target.value)}
                  >
                    {workspaces.map((ws) => (
                      <option key={ws.orgId} value={ws.orgId}>
                        {ws.name} ({ws.role})
                      </option>
                    ))}
                  </select>
                </label>
              )}
            </div>

            {workspacesQuery.isLoading ? (
              <p className="muted">{t('org.loadingWorkspaces')}</p>
            ) : workspaces.length === 0 ? (
              <p className="muted">{t('org.noWorkspaces')}</p>
            ) : (
              activeWorkspace && (
                <div className="v1-balance-strip">
                  <span>
                    <strong>{activeWorkspace.name}</strong> · <code>{activeWorkspace.orgId}</code>
                  </span>
                  <span>
                    {t('org.roleLabel')}: <strong>{activeWorkspace.role}</strong>
                  </span>
                </div>
              )
            )}

            <div className="links-grid" style={{ marginTop: 16 }}>
              <form
                className="link-card"
                onSubmit={(e) => {
                  e.preventDefault();
                  const trimmed = newOrgName.trim();
                  if (trimmed) createWorkspaceMutation.mutate(trimmed);
                }}
              >
                <h3>{t('org.createHeading')}</h3>
                <label htmlFor="org-create-name">{t('org.orgNameLabel')}</label>
                <input
                  id="org-create-name"
                  type="text"
                  required
                  value={newOrgName}
                  onChange={(e) => setNewOrgName(e.target.value)}
                />
                <button
                  type="submit"
                  className="btn btn-primary btn-sm"
                  disabled={createWorkspaceMutation.isPending}
                >
                  {t('org.createBtn')}
                </button>
              </form>

              <form
                className="link-card"
                onSubmit={(e) => {
                  e.preventDefault();
                  const trimmed = inviteTokenInput.trim();
                  if (trimmed) acceptInviteMutation.mutate(trimmed);
                }}
              >
                <h3>{t('org.acceptInviteHeading')}</h3>
                <label htmlFor="org-accept-token">{t('org.inviteTokenLabel')}</label>
                <input
                  id="org-accept-token"
                  type="text"
                  required
                  value={inviteTokenInput}
                  onChange={(e) => setInviteTokenInput(e.target.value)}
                />
                <button
                  type="submit"
                  className="btn btn-secondary btn-sm"
                  disabled={acceptInviteMutation.isPending}
                >
                  {t('org.acceptInviteBtn')}
                </button>
              </form>
            </div>
          </section>

          {activeWorkspace && (
            <div className="v2-tabs" role="tablist" aria-label={t('org.workspacesHeading')}>
              {(activeWorkspace.role === 'organizer' ||
                activeWorkspace.role === 'coordinator' ||
                activeWorkspace.role === 'intake') && (
                <button
                  type="button"
                  role="tab"
                  aria-selected={activeOrgTab === 'inventory'}
                  className={`v2-tab-btn ${activeOrgTab === 'inventory' ? 'active' : ''}`}
                  onClick={() => setActiveOrgTab('inventory')}
                >
                  {t('org.inv.heading')}
                </button>
              )}
              {(activeWorkspace.role === 'organizer' ||
                activeWorkspace.role === 'coordinator' ||
                activeWorkspace.role === 'shelter') && (
                <button
                  type="button"
                  role="tab"
                  aria-selected={activeOrgTab === 'requests' || activeWorkspace.role === 'shelter'}
                  className={`v2-tab-btn ${
                    activeOrgTab === 'requests' || activeWorkspace.role === 'shelter' ? 'active' : ''
                  }`}
                  onClick={() => setActiveOrgTab('requests')}
                >
                  {t('org.req.heading')}
                </button>
              )}
              {(activeWorkspace.role === 'organizer' ||
                activeWorkspace.role === 'coordinator') && (
                <button
                  type="button"
                  role="tab"
                  aria-selected={activeOrgTab === 'trips'}
                  className={`v2-tab-btn ${activeOrgTab === 'trips' ? 'active' : ''}`}
                  onClick={() => setActiveOrgTab('trips')}
                >
                  {t('org.trip.heading')}
                </button>
              )}
              {(activeWorkspace.role === 'organizer' ||
                activeWorkspace.role === 'coordinator' ||
                activeWorkspace.role === 'shelter' ||
                activeWorkspace.role === 'intake' ||
                activeWorkspace.role === 'volunteer') && (
                <button
                  type="button"
                  role="tab"
                  aria-selected={activeOrgTab === 'dispatch' || activeWorkspace.role === 'volunteer'}
                  className={`v2-tab-btn ${
                    activeOrgTab === 'dispatch' || activeWorkspace.role === 'volunteer' ? 'active' : ''
                  }`}
                  onClick={() => setActiveOrgTab('dispatch')}
                >
                  {t('org.disp.heading')}
                </button>
              )}
              {canManageOrg && (
                <>
                  <button
                    type="button"
                    role="tab"
                    aria-selected={activeOrgTab === 'handover'}
                    className={`v2-tab-btn ${activeOrgTab === 'handover' ? 'active' : ''}`}
                    onClick={() => setActiveOrgTab('handover')}
                  >
                    {t('org.hand.heading')}
                  </button>
                  <button
                    type="button"
                    role="tab"
                    aria-selected={activeOrgTab === 'members'}
                    className={`v2-tab-btn ${activeOrgTab === 'members' ? 'active' : ''}`}
                    onClick={() => setActiveOrgTab('members')}
                  >
                    {t('org.membersHeading')}
                  </button>
                </>
              )}
            </div>
          )}

          {activeWorkspace &&
            (activeWorkspace.role === 'organizer' ||
              activeWorkspace.role === 'coordinator' ||
              activeWorkspace.role === 'intake') &&
            activeOrgTab === 'inventory' && (
              <OrgInventoryPanel
                uid={user.uid}
                orgId={activeWorkspace.orgId}
                role={activeWorkspace.role}
                locationIds={activeWorkspace.locationIds}
              />
            )}

          {activeWorkspace &&
            (activeWorkspace.role === 'organizer' ||
              activeWorkspace.role === 'coordinator' ||
              activeWorkspace.role === 'shelter') &&
            (activeOrgTab === 'requests' || activeWorkspace.role === 'shelter') && (
              <OrgRequestsPanel
                uid={user.uid}
                orgId={activeWorkspace.orgId}
                role={activeWorkspace.role}
                shelterId={activeWorkspace.shelterId}
                onPrefillTrip={(prefill) => {
                  setTripPrefill(prefill);
                  setActiveOrgTab('trips');
                }}
              />
            )}

          {activeWorkspace &&
            (activeWorkspace.role === 'organizer' ||
              activeWorkspace.role === 'coordinator') &&
            activeOrgTab === 'trips' && (
              <OrgTripsPanel
                uid={user.uid}
                orgId={activeWorkspace.orgId}
                prefill={tripPrefill}
              />
            )}

          {activeWorkspace &&
            (activeWorkspace.role === 'organizer' ||
              activeWorkspace.role === 'coordinator' ||
              activeWorkspace.role === 'shelter' ||
              activeWorkspace.role === 'intake' ||
              activeWorkspace.role === 'volunteer') &&
            (activeOrgTab === 'dispatch' || activeWorkspace.role === 'volunteer') && (
              <OrgDispatchPanel
                uid={user.uid}
                orgId={activeWorkspace.orgId}
                role={activeWorkspace.role}
                shelterId={activeWorkspace.shelterId}
              />
            )}

          {activeWorkspace && canManageOrg && activeOrgTab === 'handover' && (
            <OrgHandoverPanel
              uid={user.uid}
              orgId={activeWorkspace.orgId}
              onJumpToTab={setActiveOrgTab}
            />
          )}

          {activeWorkspace && canManageOrg && activeOrgTab === 'members' && (
            <section className="card" aria-labelledby="org-members-heading">
              <h2 id="org-members-heading">{t('org.membersHeading')}</h2>

              <form
                className="custom-setup"
                onSubmit={(e) => {
                  e.preventDefault();
                  if (inviteEmail.trim()) createInviteMutation.mutate();
                }}
              >
                <h3>{t('org.inviteMemberHeading')}</h3>
                <div className="policy-grid">
                  <label htmlFor="org-invite-email">
                    {t('org.emailLabel')}
                    <input
                      id="org-invite-email"
                      type="email"
                      required
                      value={inviteEmail}
                      onChange={(e) => setInviteEmail(e.target.value)}
                    />
                  </label>
                  <label htmlFor="org-invite-role">
                    {t('org.roleLabel')}
                    <select
                      id="org-invite-role"
                      value={inviteRole}
                      onChange={(e) => setInviteRole(e.target.value as OrgRole)}
                    >
                      {ORG_ROLES.map((r) => (
                        <option key={r} value={r}>
                          {r}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label htmlFor="org-invite-locs">
                    {t('org.locationIdsLabel')}
                    <input
                      id="org-invite-locs"
                      type="text"
                      value={inviteLocationIds}
                      onChange={(e) => setInviteLocationIds(e.target.value)}
                      placeholder="HUB1,HUB2"
                    />
                  </label>
                  <label htmlFor="org-invite-shelter">
                    {t('org.shelterIdLabel')}
                    <input
                      id="org-invite-shelter"
                      type="text"
                      value={inviteShelterId}
                      onChange={(e) => setInviteShelterId(e.target.value)}
                      placeholder="A"
                    />
                  </label>
                </div>
                <div className="btn-row">
                  <button
                    type="submit"
                    className="btn btn-primary btn-sm"
                    disabled={createInviteMutation.isPending}
                  >
                    {t('org.sendInviteBtn')}
                  </button>
                </div>
                {createdInviteToken && (
                  <div className="alert alert-warn" role="status">
                    <strong>{t('org.inviteCreatedLabel')}</strong>{' '}
                    <code>{createdInviteToken}</code>
                  </div>
                )}
              </form>

              <div className="v1-table-wrap" style={{ marginTop: 16 }}>
                <table className="v1-site-table">
                  <thead>
                    <tr>
                      <th scope="col">{t('org.emailLabel')}</th>
                      <th scope="col">{t('org.roleLabel')}</th>
                      <th scope="col">{t('v2.col.status')}</th>
                      <th scope="col">{t('v1.table.colAction')}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(membersQuery.data?.members ?? []).map((m) => (
                      <tr key={m.uid}>
                        <td>{m.email}</td>
                        <td>
                          <select
                            aria-label={`${m.email} ${t('org.roleLabel')}`}
                            value={m.role}
                            disabled={m.status === 'REMOVED' || updateMemberMutation.isPending}
                            onChange={(e) =>
                              updateMemberMutation.mutate({
                                uid: m.uid,
                                role: e.target.value as OrgRole,
                              })
                            }
                          >
                            {ORG_ROLES.map((r) => (
                              <option key={r} value={r}>
                                {r}
                              </option>
                            ))}
                          </select>
                        </td>
                        <td>{m.status}</td>
                        <td>
                          {m.status === 'ACTIVE' && m.uid !== user.uid && (
                            <button
                              type="button"
                              className="btn btn-danger btn-sm"
                              disabled={updateMemberMutation.isPending}
                              onClick={() =>
                                updateMemberMutation.mutate({
                                  uid: m.uid,
                                  status: 'REMOVED',
                                })
                              }
                            >
                              {t('org.removeMemberBtn')}
                            </button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          )}
        </>
      )}
    </main>
  );
}
