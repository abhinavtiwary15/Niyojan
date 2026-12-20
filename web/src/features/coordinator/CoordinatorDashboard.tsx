import { pushWorkspaceEntry, replaceWorkspaceEntry, backWithinWorkspace } from '../../ui/workspaceHistory';
import { Alert } from '@/components/ui/alert';
import { NativeSelect, NativeSelectOption } from '@/components/ui/native-select';
import { Badge } from '@/components/ui/badge';
import { Table, TableHeader, TableBody, TableRow, TableHead, TableCell } from '@/components/ui/table';
import { useEffect, useMemo, useRef, useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { prepareCreateDraft, type TabSession } from '../../api/auth';
import { ApiError, apiClient } from '../../api/client';
import { roundQueryKeys, type SyncStatus } from '../../api/queries';
import type { Proposal, SiteState, Snapshot } from '../../api/types';
import {
  formatApiErrorBanner,
  getSyncBlockMessage,
} from '../../i18n/errors';
import { useLocale } from '../../i18n/locale';
import { WorkspaceBack } from '../../ui/WorkspaceBack';
import { LanguageSwitch } from '../../ui/LanguageSwitch';
import { QrCode } from '../../ui/QrCode';
import {
  formatIstTime,
  formatPackWord,
  formatUnitWord,
  formatUnitsAndPacks,
  type ResourceKind,
} from '../../ui/format';
import { DispatchView } from '../dispatch/DispatchView';
import { ApproveAlertDialog } from './ApproveAlertDialog';
import { EditNeedSheet } from './EditNeedSheet';
import { LedgerSection } from './LedgerSection';
import { StockComparisonBar } from './StockComparisonBar';

interface CoordinatorDashboardProps {
  session: TabSession;
  snapshot: Snapshot;
  syncStatus: SyncStatus;
  activeResource?: ResourceKind;
  onSwitchResource?: (resource: ResourceKind) => void;
  onHome: () => void;
  onSetup: () => void;
  onBack: () => void;
  onEditDirty: (dirty: boolean) => void;
  visible: boolean;
  onSessionReplaced: (next: TabSession) => void;
}

interface StoredProposal {
  proposal: Proposal;
  approved: boolean;
  staleError: string | null;
}

interface ApprovedReceipt {
  version: number;
  summaryLines: string[];
}

export function CoordinatorDashboard({
  session,
  snapshot,
  syncStatus,
  activeResource = 'blankets',
  onSwitchResource,
  onSessionReplaced,
  onBack, onHome, onSetup,
  onEditDirty,
  visible,
}: CoordinatorDashboardProps) {
  const { locale, t } = useLocale();
  const queryClient = useQueryClient();

  const snapMeta = snapshot as Snapshot & { resourceType?: ResourceKind; packSize?: number };
  const snapshotResource: ResourceKind =
    snapMeta.resourceType === 'hygiene_kits' ? 'hygiene_kits' : activeResource;
  const packSize = typeof snapMeta.packSize === 'number' && snapMeta.packSize > 1 ? snapMeta.packSize : 1;
  const isMutatingRef = useRef(false);
  const [editSheetDirty, setEditSheetDirty] = useState(false);
  useEffect(() => onEditDirty(editSheetDirty), [editSheetDirty, onEditDirty]);

  const [activeNav, setActiveNav] = useState<'allocation' | 'dispatch' | 'ledger'>(() => {
    if (typeof window !== 'undefined') {
      const view = new URLSearchParams(window.location.search).get('view');
      if (view === 'dispatch' || view === 'ledger') return view;
    }
    return 'allocation';
  });
  const [editFocusSite, setEditFocusSite] = useState<string | null>(null);
  const [reviewOpen, setReviewOpen] = useState(() => new URLSearchParams(location.search).has('review'));

  const [proposalState, setProposalState] = useState<StoredProposal | null>(null);
  const [approvalReceipt, setApprovedReceipt] = useState<ApprovedReceipt | null>(null);
  const approvedReceipt =
    approvalReceipt && snapshot.version <= approvalReceipt.version ? approvalReceipt : null;
  const [editingSite, setEditingSite] = useState<SiteState | null>(
    () => snapshot.sites.find((site) => site.site === new URLSearchParams(location.search).get('site')) ?? null,
  );
  const sitesRef = useRef(snapshot.sites);
  sitesRef.current = snapshot.sites;
  const [editServerError, setEditServerError] = useState<string | null>(null);
  const [showApproveDialog, setShowApproveDialog] = useState(false);
  const [approveDialogError, setApproveDialogError] = useState<string | null>(null);
  const [uncertainApproval, setUncertainApproval] = useState(false);
  const [previewError, setPreviewError] = useState<string | null>(null);

  const [copiedRole, setCopiedRole] = useState<'v1' | 'v2' | null>(null);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);
  const [confirmReset, setConfirmReset] = useState(false);
  const [isResetting, setIsResetting] = useState(false);

  // Refs for focus restoration & section navigation
  const editTriggerRefs = useRef<Record<string, HTMLButtonElement | null>>({});
  const approveTriggerRef = useRef<HTMLButtonElement | null>(null);
  const approvedHeadingRef = useRef<HTMLHeadingElement | null>(null);
  const proposalHeadingRef = useRef<HTMLHeadingElement | null>(null);
  const siteTableRef = useRef<HTMLTableElement | null>(null);
  const newestLedgerGroupRef = useRef<HTMLDivElement | null>(null);

  // Retain Idempotency-Key per intent across uncertain timeouts/502/503/504/429
  const editKeyRef = useRef<Record<string, { version: number; need: number; key: string }>>({});
  const previewKeyRef = useRef<{ version: number; key: string } | null>(null);
  const approveKeyRef = useRef<Record<string, { version: number; key: string }>>({});

  const invalidateRound = async () => {
    await Promise.all([
      queryClient.invalidateQueries({
        queryKey: roundQueryKeys.snapshot(session.roundId, 'coordinator'),
      }),
      queryClient.invalidateQueries({ queryKey: roundQueryKeys.ledger(session.roundId) }),
    ]);
  };

  // Detect server-side version advancement invalidating open preview / approval dialog
  const isProposalStale =
    reviewOpen && proposalState !== null &&
    !proposalState.approved &&
    (proposalState.proposal.baseVersion !== snapshot.version || proposalState.staleError !== null);

  useEffect(() => {
    if (isProposalStale && showApproveDialog) {
      const route = new URL(location.href);
      if (!route.searchParams.has('screen') && route.searchParams.has('confirm')) {
        route.searchParams.delete('confirm');
        replaceWorkspaceEntry(route);
      }
      setShowApproveDialog(false);
      window.requestAnimationFrame(() => proposalHeadingRef.current?.focus());
    }
  }, [isProposalStale, showApproveDialog]);

  const loadsBySite = useMemo(
    () =>
      new Map(
        snapshot.loads
          .filter((load) => load.status !== 'CLOSED' && load.status !== 'CANCELLED')
          .map((load) => [load.site, load]),
      ),
    [snapshot.loads],
  );

  const reservedBySite = useMemo(() => {
    const map = new Map<string, number>();
    for (const s of snapshot.sites) {
      const load = loadsBySite.get(s.site);
      const reservedUnits =
        load && (load.status === 'OPEN' || load.status === 'CLAIMED') ? load.units : 0;
      map.set(s.site, reservedUnits);
    }
    return map;
  }, [snapshot.sites, loadsBySite]);

  const stockBalanceMismatch = useMemo(() => {
    const { received, available, reserved, inTransit, delivered } = snapshot.stock;
    return received !== available + reserved + inTransit + delivered;
  }, [snapshot.stock]);

  const editNeedMutation = useMutation({
    mutationFn: async ({ site, need }: { site: string; need: number }) => {
      const existing = editKeyRef.current[site];
      const key =
        existing && existing.version === snapshot.version && existing.need === need
          ? existing.key
          : crypto.randomUUID();
      editKeyRef.current[site] = { version: snapshot.version, need, key };

      return apiClient.editNeed(
        session.roundId,
        session.token,
        site,
        { version: snapshot.version, need },
        key,
      );
    },
    onSuccess: async (_receipt, vars) => {
      const route = new URL(location.href);
      if (route.searchParams.get('site') === vars.site &&
          route.searchParams.get('roundId') === session.roundId &&
          !route.searchParams.has('screen')) {
        route.searchParams.delete('site');
        route.searchParams.delete('review');
        pushWorkspaceEntry(route);
        setReviewOpen(false);
      }
      const oldNeed = editingSite?.need ?? vars.need;
      delete editKeyRef.current[vars.site];
      setEditServerError(null);
      setErrorBanner(null);
      setProposalState(null);
      setApprovedReceipt(null);
      setPreviewError(null);
      setEditingSite(null);
      setEditSheetDirty(false);
      setStatusMessage(
        t('v1.edit.announcedChanged', {
          site: vars.site,
          oldNeed,
          newNeed: vars.need,
        }),
      );
      await invalidateRound();
    },
    onError: async (err, vars) => {
      if (err instanceof ApiError && !err.isUncertainOutcome) {
        delete editKeyRef.current[vars.site];
      }
      setEditServerError(formatApiErrorBanner(err, t, 'coord.err.editNeedFailed'));
      if (err instanceof ApiError && err.status === 409) {
        await invalidateRound();
      }
    },
  });

  useEffect(() => {
    if (!editFocusSite || editNeedMutation.isPending || syncStatus.writesBlocked) return;
    if (visible && activeNav === 'allocation') {
      editTriggerRefs.current[editFocusSite]?.focus();
    }
    setEditFocusSite(null);
  }, [activeNav, editFocusSite, editNeedMutation.isPending, syncStatus.writesBlocked, visible]);

  const previewMutation = useMutation({
    mutationFn: async () => {
      const existing = previewKeyRef.current;
      const key =
        existing && existing.version === snapshot.version
          ? existing.key
          : crypto.randomUUID();
      previewKeyRef.current = { version: snapshot.version, key };

      return apiClient.createProposal(
        session.roundId,
        session.token,
        { version: snapshot.version },
        key,
      );
    },
    onMutate: () => location.href,
    onSuccess: async (proposal, _vars, submittedFrom) => {
      previewKeyRef.current = null;
      setPreviewError(null);
      setErrorBanner(null);
      setApprovedReceipt(null);
      setProposalState({ proposal, approved: false, staleError: null });
      const url = new URL(location.href);
      if (url.href === submittedFrom && url.searchParams.get('roundId') === session.roundId &&
          !url.searchParams.has('screen') && url.searchParams.get('view') !== 'dispatch') {
        url.searchParams.delete('view');
        setActiveNav('allocation');
        url.searchParams.set('review', 'proposal');
        pushWorkspaceEntry(url);
        setReviewOpen(true);
      }
      setStatusMessage(t('coord.msg.previewReady', { version: proposal.baseVersion }));
      window.setTimeout(() => {
        proposalHeadingRef.current?.focus();
      }, 0);
    },
    onError: async (err) => {
      if (err instanceof ApiError && !err.isUncertainOutcome) {
        previewKeyRef.current = null;
      }
      const msg = formatApiErrorBanner(err, t, 'coord.err.previewFailed');
      setPreviewError(msg);
      if (err instanceof ApiError && err.status === 409) {
        await invalidateRound();
      }
    },
  });

  const approveMutation = useMutation({
    mutationFn: async ({ proposalId, baseVersion }: { proposalId: string; baseVersion: number }) => {
      const existing = approveKeyRef.current[proposalId];
      const key =
        existing && existing.version === baseVersion
          ? existing.key
          : crypto.randomUUID();
      approveKeyRef.current[proposalId] = { version: baseVersion, key };

      return apiClient.approveProposal(
        session.roundId,
        session.token,
        proposalId,
        { version: baseVersion },
        key,
      );
    },
    onSuccess: async (receipt, vars) => {
      const currentProposal = proposalState?.proposal;
      delete approveKeyRef.current[vars.proposalId];
      setUncertainApproval(false);
      setApproveDialogError(null);
      setShowApproveDialog(false);
      setErrorBanner(null);
      const route = new URL(location.href);
      if (route.searchParams.get('roundId') === session.roundId && route.searchParams.has('confirm')) {
        route.searchParams.delete('confirm');
        route.searchParams.delete('review');
        pushWorkspaceEntry(route);
        setReviewOpen(false);
      }

      const lines: string[] = [];
      if (currentProposal) {
        for (const c of currentProposal.changes) {
          const delta = c.after - c.before;
          if (delta < 0) {
            lines.push(
              `${t('v1.ledger.released')} ${formatUnitsAndPacks(Math.abs(delta), snapshotResource, packSize, t)} (${t('coord.siteLabel', { site: c.site })}).`,
            );
          } else if (delta > 0) {
            lines.push(
              `${t('v1.ledger.reserved')} ${formatUnitsAndPacks(delta, snapshotResource, packSize, t)} (${t('coord.siteLabel', { site: c.site })}).`,
            );
          }
        }
      }

      setProposalState(null);
      setApprovedReceipt({
        version: receipt.version,
        summaryLines: lines,
      });
      setStatusMessage(t('coord.msg.approved', { version: receipt.version }));
      await invalidateRound();
      window.setTimeout(() => {
        approvedHeadingRef.current?.focus();
      }, 0);
    },
    onError: async (err, vars) => {
      const isUncertain = err instanceof ApiError && err.isUncertainOutcome;
      if (!isUncertain) {
        delete approveKeyRef.current[vars.proposalId];
      }

      if (isUncertain) {
        setUncertainApproval(true);
        setShowApproveDialog(false);
        setErrorBanner(null);
        await invalidateRound();
        return;
      }

      const msg = formatApiErrorBanner(err, t, 'coord.err.approveFailed');
      setApproveDialogError(msg);
      if (err instanceof ApiError && err.status === 409) {
        setShowApproveDialog(false);
        setProposalState((prev) =>
          prev && prev.proposal.proposalId === vars.proposalId
            ? { ...prev, staleError: msg }
            : prev,
        );
        window.requestAnimationFrame(() => proposalHeadingRef.current?.focus());
        await invalidateRound();
      }
    },
  });

  const handleCheckApprovalStatus = async () => {
    await invalidateRound();
    if (proposalState && snapshot.version > proposalState.proposal.baseVersion) {
      delete approveKeyRef.current[proposalState.proposal.proposalId];
      setUncertainApproval(false);
      setProposalState(null);
      setApprovedReceipt({
        version: snapshot.version,
        summaryLines: [],
      });
    }
  };

  const handleCopyLink = async (role: 'v1' | 'v2', url: string) => {
    try {
      await navigator.clipboard.writeText(url);
      setCopiedRole(role);
      setStatusMessage(t('coord.msg.copiedLink', { vol: role === 'v1' ? 'A' : 'B' }));
      window.setTimeout(() => setCopiedRole(null), 2000);
    } catch {
      setErrorBanner(t('coord.err.copyFailed'));
    }
  };

  const handleConfirmReset = async () => {
    setIsResetting(true);
    setErrorBanner(null);
    try {
      const draft = await prepareCreateDraft(
        snapshotResource === 'hygiene_kits'
          ? ({ mode: 'design_v3_kits' } as unknown as Parameters<typeof prepareCreateDraft>[0])
          : { mode: 'demo' },
      );
      const created = await apiClient.createRound(draft.request);
      queryClient.removeQueries({ queryKey: roundQueryKeys.all });
      editKeyRef.current = {};
      previewKeyRef.current = null;
      approveKeyRef.current = {};
      setProposalState(null);
      setApprovedReceipt(null);
      setUncertainApproval(false);
      setPreviewError(null);
      setStatusMessage(null);
      setErrorBanner(null);
      setCopiedRole(null);
      setConfirmReset(false);
      onSessionReplaced({
        roundId: created.roundId,
        token: draft.coordinatorToken,
        role: 'coordinator',
        expiresAt: created.expiresAt,
        volunteerLinks: draft.volunteerLinks,
      });
    } catch (err) {
      setErrorBanner(formatApiErrorBanner(err, t, 'coord.err.resetFailed'));
    } finally {
      setIsResetting(false);
    }
  };

  const syncBlockMsg = getSyncBlockMessage(syncStatus, t);
  const sortedSites = useMemo(
    () => snapshot.sites.slice().sort((a, b) => a.site.localeCompare(b.site)),
    [snapshot.sites],
  );

  // Derive proposal status & actionable changes
  const activeProposal = reviewOpen && proposalState && !isProposalStale ? proposalState.proposal : null;
  const actionableChanges = useMemo(
    () =>
      activeProposal
        ? activeProposal.changes.filter((c) => c.after !== c.before)
        : [],
    [activeProposal],
  );
  const projectedBySite = useMemo(() => {
    const map = new Map(reservedBySite);
    if (activeProposal) {
      for (const c of activeProposal.changes) {
        map.set(c.site, c.after);
      }
    }
    return map;
  }, [reservedBySite, activeProposal]);

  const changesBySite = useMemo(
    () => new Map(activeProposal?.changes.map((c) => [c.site, c]) ?? []),
    [activeProposal],
  );

  // Identify held sites in live state (outstanding >= minimum but reserved == 0)
  const heldSite = useMemo(() => {
    for (const s of sortedSites) {
      const res = reservedBySite.get(s.site) ?? 0;
      const outstanding = Math.max(0, s.need - s.delivered);
      const status = loadsBySite.get(s.site)?.status;
      if (outstanding >= s.minimum && res === 0 && status !== 'OUT' && status !== 'RETURN_DUE') {
        return s;
      }
    }
    return null;
  }, [sortedSites, reservedBySite, loadsBySite]);

  const packBlockedSite = useMemo(() => {
    if (!activeProposal) return null;
    for (const c of activeProposal.changes) {
      if ((c.blockers as string[] | undefined)?.includes('PACK_SIZE_PREVENTS_ALLOCATION')) {
        const s = sortedSites.find((site) => site.site === c.site);
        if (s) return s;
      }
    }
    return null;
  }, [activeProposal, sortedSites]);

  const previewExplanation = (() => {
    const release = actionableChanges.find((change) => change.after < change.before);
    const reserve = actionableChanges.find((change) => change.after > change.before);
    if (packSize > 1 || actionableChanges.length !== 2 || !release || !reserve) return null;
    const fromSite = sortedSites.find((site) => site.site === release.site);
    const toSite = sortedSites.find((site) => site.site === reserve.site);
    if (!fromSite || !toSite || reserve.before !== 0 || reserve.after !== toSite.minimum) return null;
    return t('v1.decision.transferReason', {
      fromSite: fromSite.site,
      need: fromSite.need,
      release: release.before - release.after,
      toSite: toSite.site,
      minimum: toSite.minimum,
    });
  })();

  // Build exact approval dialog body
  const approveDialogBody = useMemo(() => {
    if (!activeProposal) return '';
    const releases = actionableChanges.filter((c) => c.after < c.before);
    const reserves = actionableChanges.filter((c) => c.after > c.before);
    if (packSize <= 1 && releases.length === 1 && reserves.length === 1) {
      const rel = releases[0]!;
      const res = reserves[0]!;
      return t('v1.approveDialog.demoBody', {
        release: rel.before - rel.after,
        fromSite: rel.site,
        reserve: res.after - res.before,
        toSite: res.site,
        available: activeProposal.availableAfter,
      });
    }
    if (packSize > 1) {
      const summary = actionableChanges
        .map((c) => {
          const delta = c.after - c.before;
          const verb = delta < 0 ? t('v1.ledger.released') : t('v1.ledger.reserved');
          return `${verb} ${formatUnitsAndPacks(Math.abs(delta), snapshotResource, packSize, t)} (${t('coord.siteLabel', { site: c.site })})`;
        })
        .join(', ');
      const availPacks = Math.floor(activeProposal.availableAfter / packSize);
      return t('v3.approveDialog.kitsBody', {
        summary,
        available: activeProposal.availableAfter,
        unit: formatUnitWord(snapshotResource, activeProposal.availableAfter, t),
        availPacks,
        packUnit: formatPackWord(availPacks, t),
      });
    }
    return t('v1.approveDialog.genericBody', {
      count: actionableChanges.length,
      available: activeProposal.availableAfter,
    });
  }, [activeProposal, actionableChanges, packSize, snapshotResource, t]);

  isMutatingRef.current =
    editNeedMutation.isPending ||
    previewMutation.isPending ||
    approveMutation.isPending ||
    isResetting;

  const handleResourceSelect = (nextResource: ResourceKind) => {
    if (nextResource === snapshotResource || !onSwitchResource) return;
    if (editingSite !== null && editSheetDirty) {
      setErrorBanner(t('v3.switchGuardUnsaved'));
      return;
    }
    if (isMutatingRef.current) {
      setErrorBanner(t('v3.switchGuardMutating'));
      return;
    }
    setProposalState(null);
    setApprovedReceipt(null);
    setShowApproveDialog(false);
    setEditingSite(null);
    setErrorBanner(null);
    onSwitchResource(nextResource);
  };

  const hasEligibleDispatchTasks = useMemo(
    () =>
      snapshot.loads.some(
        (l) =>
          l.status === 'OPEN' ||
          l.status === 'CLAIMED' ||
          l.status === 'OUT' ||
          l.status === 'RETURN_DUE',
      ),
    [snapshot.loads],
  );

  const scrollToSection = (section: 'allocation' | 'ledger') => {
    requestAnimationFrame(() => {
      const target = document.getElementById(section);
      target?.focus({ preventScroll: true });
      target?.scrollIntoView({ block: 'start' });
    });
  };

  useEffect(() => {
    const onPop = () => {
      const params = new URLSearchParams(location.search);
      const view = params.get('view');
      const section = view === 'dispatch' || view === 'ledger' ? view : 'allocation';
      setActiveNav(section);
      setReviewOpen(params.has('review'));
      if (params.get('roundId') === session.roundId) {
        const code = params.get('site');
        setEditingSite(sitesRef.current.find((site) => site.site === code) ?? null);
        if (!code) setEditSheetDirty(false);
      }
      setShowApproveDialog(params.get('confirm') === 'allocation');
      if (!params.has('screen') && section !== 'dispatch') scrollToSection(section);
    };
    addEventListener('workspacepopstate', onPop);
    return () => removeEventListener('workspacepopstate', onPop);
  }, [session.roundId]);

  const navigateToSection = (section: 'allocation' | 'dispatch' | 'ledger') => {
    setActiveNav(section);
    const url = new URL(location.href);
    if (section === 'allocation') url.searchParams.delete('view');
    else url.searchParams.set('view', section);
    if (section !== 'dispatch') {
      url.searchParams.delete('tab');
      url.searchParams.delete('task');
    }
    if (section !== 'allocation') url.searchParams.delete('review');
    url.searchParams.delete('site');
    url.searchParams.delete('confirm');
    setReviewOpen(url.searchParams.has('review'));
    pushWorkspaceEntry(url);
    if (section !== 'dispatch') scrollToSection(section);
    else window.scrollTo(0, 0);
  };

  const allocationTone = stockBalanceMismatch
    ? 'error'
    : isProposalStale || (heldSite && !actionableChanges.length)
      ? 'attention'
      : approvedReceipt
        ? 'approved'
        : activeProposal && actionableChanges.length
          ? 'preview'
          : 'default';

  return (
    <div className="v1-shell operational-shell">
      <a className="skip-link" href="#allocation">
        {t('v1.skipToContent')}
      </a>

      {/* 208px Midnight Navigation Rail */}


      <div className="v1-main-column">
        <div className="workspace-masthead">
        <header className="v1-header">
          <div className="v1-header-left">
            <WorkspaceBack onBack={onBack} onHome={onHome} />
            <h1 className="v1-page-title">
              {activeNav === 'dispatch' ? t('v2.header.title') : t('v1.roundTitle')}
            </h1>
            {onSwitchResource && activeNav !== 'dispatch' && (
              <label className="v3-resource-control">
                <span>{t('v3.resourceLabel')}</span>
                <NativeSelect
                  className="v3-resource-select"
                  value={snapshotResource}
                  onChange={(e) => handleResourceSelect(e.target.value as ResourceKind)}
                >
                  <NativeSelectOption value="blankets">{t('v3.resource.blankets')}</NativeSelectOption>
                  <NativeSelectOption value="hygiene_kits">{t('v3.resource.hygiene_kits')}</NativeSelectOption>
                </NativeSelect>
              </label>
            )}
          </div>

          <div className="v1-header-right">
            <Badge className="v1-badge-sim">{t('badge.simulated')}</Badge>
            <Badge className="v1-badge-role">{t('role.coordinator')}</Badge>
            <span className="v1-header-meta tabular-nums">
              {t('topbar.lastRefreshLabel')}{' '}
              {syncStatus.lastRefreshMs ? formatIstTime(syncStatus.lastRefreshMs, locale) : '—'}
            </span>
            <LanguageSwitch />
            <button className="v1-btn-secondary" type="button" onClick={onSetup}>{t('site.newRound')}</button>
            <button
              type="button"
              className="v1-btn-secondary"
              onClick={() => setConfirmReset((v) => !v)}
            >
              {t('site.freshDemo')}
            </button>
          </div>
        </header>
        <nav className="workspace-navigation" aria-label={t('site.workspace')}>
          <a
            href="#allocation"
            className={`workspace-link ${activeNav === 'allocation' ? 'active' : ''}`}
            aria-current={activeNav === 'allocation' ? 'page' : undefined}
            onClick={(e) => {
              e.preventDefault();
              navigateToSection('allocation');
            }}
          >
            <span>{t('v1.nav.allocation')}</span>
          </a>
          <a
            href="#dispatch"
            className={`workspace-link ${activeNav === 'dispatch' ? 'active' : ''}`}
            aria-current={activeNav === 'dispatch' ? 'page' : undefined}
            onClick={(e) => {
              e.preventDefault();
              navigateToSection('dispatch');
            }}
          >
            <span>{t('v1.nav.dispatch')}</span>
          </a>
          <a
            href="#ledger"
            className={`workspace-link ${activeNav === 'ledger' ? 'active' : ''}`}
            aria-current={activeNav === 'ledger' ? 'page' : undefined}
            onClick={(e) => {
              e.preventDefault();
              navigateToSection('ledger');
            }}
          >
            <span>{t('v1.nav.ledger')}</span>
          </a>
        </nav>
        </div>

        <main className="v1-workspace">
          {/* Polite live announcements */}
          <div className="sr-live" role="status" aria-live="polite">
            {statusMessage ?? ''}
          </div>

          {confirmReset && (
            <section className="card alert-card" role="dialog" aria-label={t('coord.resetDialogAria')}>
              <p>
                <strong>{t('coord.resetTitle')}</strong> {t('site.freshDetail')}
              </p>
              <p>{t('coord.resetDesc')}</p>
              <div className="btn-row">
                <button
                  type="button"
                  className="v1-btn-primary-lg"
                  onClick={handleConfirmReset}
                  disabled={isResetting}
                >
                  {isResetting ? t('coord.resetConfirming') : t('coord.resetConfirmBtn')}
                </button>
                <button
                  type="button"
                  className="v1-btn-secondary"
                  onClick={() => setConfirmReset(false)}
                  disabled={isResetting}
                >
                  {t('coord.cancelBtn')}
                </button>
              </div>
            </section>
          )}

          {syncBlockMsg && (
            <Alert className="alert alert-warn" role="status">{syncBlockMsg}</Alert>
          )}

          {errorBanner && (
            <Alert className="alert alert-error" role="alert">{errorBanner}</Alert>
          )}

          {activeNav === 'dispatch' ? (
            <DispatchView
              visible={visible}
              session={session}
              snapshot={snapshot}
              syncStatus={syncStatus}
              onAnnouncement={setStatusMessage}
            />
          ) : (
            <div className="v1-sheet-card allocation-worksheet">
            {/* Section 1: Allocation / Proposal Review */}
            <section
              id="allocation"
              tabIndex={-1}
              className="v1-section"
              aria-labelledby="allocation-heading"
            >
              <div className="v1-section-head">
                <div className="v1-section-title-group">
                  <h2
                    id="allocation-heading"
                    ref={approvedReceipt ? approvedHeadingRef : proposalHeadingRef}
                    tabIndex={-1}
                    className="v1-section-heading"
                  >
                    {approvedReceipt
                      ? t('v1.status.approved')
                      : activeProposal
                        ? t('v1.proposal.reviewHeading')
                        : t('v1.bar.liveAllocation')}
                  </h2>

                  {editNeedMutation.isSuccess && !proposalState && !approvedReceipt &&
                    !stockBalanceMismatch && !previewError && (
                    <Badge className="v1-status-pill v1-status-pill--updated">
                      {t('v1.status.needUpdated')}
                    </Badge>
                  )}
                  {stockBalanceMismatch && (
                    <Badge className="v1-status-pill v1-status-pill--error">
                      {t('v1.status.balanceReview')}
                    </Badge>
                  )}
                  {!stockBalanceMismatch && isProposalStale && (
                    <Badge className="v1-status-pill v1-status-pill--stale">
                      {t('v1.status.stale')}
                    </Badge>
                  )}
                  {!stockBalanceMismatch && activeProposal && actionableChanges.length > 0 && (
                    <Badge className="v1-status-pill v1-status-pill--pending">
                      {t('v1.status.pendingApproval')}
                    </Badge>
                  )}
                </div>

                <span className="v1-total-label tabular-nums">
                  {packSize > 1
                    ? t('v3.header.totalUnitsPacks', {
                        total: snapshot.stock.received,
                        unit: formatUnitWord(snapshotResource, snapshot.stock.received, t),
                        packs: Math.floor(snapshot.stock.received / packSize),
                        packUnit: formatPackWord(Math.floor(snapshot.stock.received / packSize), t),
                      })
                    : t('v1.header.totalBlankets', { total: snapshot.stock.received })}
                </span>
              </div>

              <div
                className="v1-proposal-split"
                data-tone={allocationTone}
                data-preview={Boolean(activeProposal && actionableChanges.length > 0 && !isProposalStale)}
              >
                <div className="v1-bars-col">
                  <StockComparisonBar
                    label={t('v1.bar.currentStock')}
                    showFlow={!activeProposal || isProposalStale || actionableChanges.length === 0}
                    totalReceived={snapshot.stock.received}
                    sites={sortedSites}
                    reservedBySite={reservedBySite}
                    available={snapshot.stock.available}
                    inTransit={snapshot.stock.inTransit}
                    delivered={snapshot.stock.delivered}
                  />

                  {activeProposal && actionableChanges.length > 0 && !isProposalStale && (
                    <StockComparisonBar
                      label={t('v1.bar.afterApproval')}
                      totalReceived={snapshot.stock.received}
                      sites={sortedSites}
                      reservedBySite={projectedBySite}
                      available={activeProposal.availableAfter}
                      inTransit={snapshot.stock.inTransit}
                      delivered={snapshot.stock.delivered}
                      projected
                    />
                  )}
                </div>

                {/* Right Decision Column (38%) */}
                <div className="v1-decision-col">
                  {stockBalanceMismatch ? (
                    <>
                      <div>
                        <h3 className="v1-decision-headline">{t('v1.status.balanceReview')}</h3>
                        <p className="v1-decision-body">{t('v1.decision.balanceMismatchBody')}</p>
                      </div>
                      <div className="v1-decision-actions">
                        <button
                          type="button"
                          className="v1-btn-primary-lg"
                          onClick={() => void invalidateRound()}
                        >
                          {t('v1.decision.reloadBtn')}
                        </button>
                      </div>
                    </>
                  ) : uncertainApproval ? (
                    <>
                      <div>
                        <h3 className="v1-decision-headline">{t('v1.decision.checkingApproval')}</h3>
                      </div>
                      <div className="v1-decision-actions">
                        <button
                          type="button"
                          className="v1-btn-primary-lg"
                          onClick={() => void handleCheckApprovalStatus()}
                        >
                          {t('v1.decision.checkStatusBtn')}
                        </button>
                      </div>
                    </>
                  ) : isProposalStale ? (
                    <>
                      <div>
                        <h3 className="v1-decision-headline">{t('v1.decision.staleHeadline')}</h3>
                        <p className="v1-decision-body">{t('v1.decision.staleBody')}</p>
                      </div>
                      <div className="v1-decision-actions">
                        <button
                          type="button"
                          className="v1-btn-primary-lg"
                          onClick={() => previewMutation.mutate()}
                          disabled={syncStatus.writesBlocked || previewMutation.isPending}
                        >
                          {previewMutation.isPending
                            ? t('v1.decision.previewing')
                            : t('v1.decision.refreshPreviewBtn')}
                        </button>
                      </div>
                    </>
                  ) : previewMutation.isPending ? (
                    <div>
                      <h3 className="v1-decision-headline">{t('v1.decision.previewing')}</h3>
                    </div>
                  ) : previewError ? (
                    <>
                      <div>
                        <h3 className="v1-decision-headline">
                          {t('v1.decision.previewFailedHeadline')}
                        </h3>
                        <p className="v1-decision-body">{previewError}</p>
                      </div>
                      <div className="v1-decision-actions">
                        <button
                          type="button"
                          className="v1-btn-primary-lg"
                          onClick={() => previewMutation.mutate()}
                          disabled={syncStatus.writesBlocked}
                        >
                          {t('v1.decision.retryPreviewBtn')}
                        </button>
                      </div>
                    </>
                  ) : approvedReceipt ? (
                    <>
                      <div>
                        {approvedReceipt.summaryLines.map((line, i) => (
                          <p key={i} className="v1-decision-body">
                            {line}
                          </p>
                        ))}
                        <p className="v1-decision-body">
                          {t('coord.available')}: {formatUnitsAndPacks(snapshot.stock.available, snapshotResource, packSize, t)}
                        </p>
                      </div>
                      <div className="v1-decision-actions">
                        <div className="btn-row">
                          <button
                            type="button"
                            className="v1-btn-primary-lg"
                            onClick={() => {
                              navigateToSection('ledger');
                              window.setTimeout(() => {
                                newestLedgerGroupRef.current?.focus();
                              }, 50);
                            }}
                          >
                            {t('v1.decision.viewLedgerBtn')}
                          </button>
                          {hasEligibleDispatchTasks && (
                            <button
                              type="button"
                              className="v1-btn-secondary"
                              onClick={() => navigateToSection('dispatch')}
                            >
                              {t('v1.decision.openDispatchBtn')}
                            </button>
                          )}
                        </div>
                      </div>
                    </>
                  ) : activeProposal ? (
                    actionableChanges.length === 0 ? (
                      <>
                        <div>
                          <h3 className="v1-decision-headline">
                            {packBlockedSite
                              ? t('v3.decision.packPreventsHeadline')
                              : heldSite
                                ? t('v1.decision.insufficientHeadline')
                                : t('v1.decision.noChangesHeadline')}
                          </h3>
                          <p className="v1-decision-body">
                            {packBlockedSite
                              ? t('v3.decision.packPreventsBody', {
                                  minimum: packBlockedSite.minimum,
                                  packSize,
                                })
                              : heldSite
                                ? t('v1.decision.insufficientBody', {
                                    site: heldSite.site,
                                    minimum: heldSite.minimum,
                                    available: snapshot.stock.available,
                                    short: Math.max(0, heldSite.minimum - snapshot.stock.available),
                                  })
                                : t('v1.decision.noChangesBody')}
                          </p>
                        </div>
                        <div className="v1-decision-actions">
                          <button
                            type="button"
                            className="v1-btn-secondary"
                            onClick={() => siteTableRef.current?.focus()}
                          >
                            {t('v1.decision.reviewNeedsBtn')}
                          </button>
                        </div>
                      </>
                    ) : (
                      <>
                        <div>
                          <h3 className="v1-decision-headline">
                            {actionableChanges
                              .map((c) => {
                                const delta = c.after - c.before;
                                if (packSize > 1) {
                                  const packs = Math.floor(Math.abs(delta) / packSize);
                                  const verb =
                                    delta < 0 ? t('v1.proposal.release') : t('v1.proposal.reserve');
                                  return `${verb} ${packs} ${formatPackWord(packs, t)}`;
                                }
                                return delta < 0
                                  ? `${t('v1.proposal.release')} ${Math.abs(delta)}`
                                  : `${t('v1.proposal.reserve')} ${delta}`;
                              })
                              .join(' · ')}
                          </h3>
                          <p className="v1-decision-body">{previewExplanation ?? approveDialogBody}</p>
                        </div>
                        <div className="v1-decision-actions">
                          <button
                            ref={approveTriggerRef}
                            type="button"
                            className="v1-btn-primary-lg"
                            onClick={() => {
                              const route = new URL(location.href);
                              route.searchParams.set('confirm', 'allocation');
                              pushWorkspaceEntry(route);
                              setApproveDialogError(null);
                              setShowApproveDialog(true);
                            }}
                            disabled={
                              syncStatus.writesBlocked ||
                              approveMutation.isPending ||
                              stockBalanceMismatch
                            }
                          >
                            {t('v1.decision.approveProposalBtn')}
                          </button>
                          <p className="v1-decision-helper">{t('v1.decision.approveHelper')}</p>
                        </div>
                      </>
                    )
                  ) : (
                    <>
                      <div>
                        <h3 className="v1-decision-headline">
                          {heldSite
                            ? t('v1.decision.shortHeadline', {
                                site: heldSite.site,
                                short: Math.max(0, heldSite.minimum - snapshot.stock.available),
                              })
                            : t('coord.proposalHeading')}
                        </h3>
                        <p className="v1-decision-body">
                          {heldSite
                            ? t('v1.decision.shortBody', {
                                site: heldSite.site,
                                minimum: heldSite.minimum,
                                available: snapshot.stock.available,
                              })
                            : t('coord.proposalSubtitle')}
                        </p>
                      </div>
                      <div className="v1-decision-actions">
                        <button
                          type="button"
                          className="v1-btn-primary-lg"
                          onClick={() => previewMutation.mutate()}
                          disabled={syncStatus.writesBlocked || previewMutation.isPending}
                        >
                          {t('coord.previewBtn')}
                        </button>
                      </div>
                    </>
                  )}
                </div>
              </div>
            </section>

            {/* Section 2: Site Needs Table */}
            <section className="v1-section" aria-labelledby="sites-heading">
              <div className="v1-section-head">
                <div className="v1-section-title-group">
                  <h2 id="sites-heading" className="v1-section-heading">
                    {t('v1.table.heading')}
                  </h2>
                  {packSize > 1 && (
                    <span className="v3-whole-packs-note">
                      {t('v3.table.wholePacksNote', {
                        packSize,
                        unit: formatUnitWord(snapshotResource, packSize, t),
                      })}
                    </span>
                  )}
                </div>
              </div>

              <div className="v1-table-wrap">
                <Table ref={siteTableRef} tabIndex={-1} className="v1-site-table">
                  <TableHeader>
                    <TableRow>
                      <TableHead scope="col">{t('v1.table.colSite')}</TableHead>
                      <TableHead scope="col" className="num">
                        {packSize > 1
                          ? t('v3.table.needWithUnit', {
                              unit: formatUnitWord(snapshotResource, 2, t),
                            })
                          : t('v1.table.colConfirmedNeed')}
                      </TableHead>
                      <TableHead scope="col" className="num">
                        {t('v1.table.colReservedNow')}
                      </TableHead>
                      {activeProposal && !isProposalStale ? (
                        <>
                          <TableHead scope="col" className="num">
                            {t('v1.table.colProposed')}
                          </TableHead>
                          {packSize > 1 && (
                            <TableHead scope="col" className="num">
                              {t('v3.table.colPacks')}
                            </TableHead>
                          )}
                          <TableHead scope="col" className="num">
                            {t('v1.table.colChange')}
                          </TableHead>
                        </>
                      ) : (
                        <>
                          {packSize > 1 && (
                            <TableHead scope="col" className="num">
                              {t('v3.table.colPacks')}
                            </TableHead>
                          )}
                          <TableHead scope="col">{t('v1.table.colStatus')}</TableHead>
                        </>
                      )}
                      <TableHead scope="col">{t('v1.table.colAction')}</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {sortedSites.map((site) => {
                      const reservedNow = reservedBySite.get(site.site) ?? 0;
                      const outstanding = Math.max(0, site.need - site.delivered);
                      const load = loadsBySite.get(site.site);
                      const hasActiveTrip = load?.status === 'OUT' || load?.status === 'RETURN_DUE';
                      const onTheWay = load?.status === 'OUT' ? load.toDeliver : 0;
                      const isHeld = outstanding >= site.minimum && reservedNow === 0 && !hasActiveTrip;
                      const isCovered = reservedNow + onTheWay >= outstanding;
                      const proposalChange = changesBySite.get(site.site);
                      const delta = proposalChange
                        ? proposalChange.after - proposalChange.before
                        : 0;

                      return (
                        <TableRow key={site.site} className={isHeld ? 'has-subline' : undefined}>
                          <TableCell>
                            <div className="v1-site-name-cell">
                              <div className="v1-site-name-row">
                                <strong>{t('coord.siteLabel', { site: site.site })}</strong>
                                {isHeld && activeProposal && !isProposalStale && (
                                  <Badge className="v1-status-pill v1-status-pill--held">
                                    {t('v1.status.held')}
                                  </Badge>
                                )}
                              </div>
                              {onTheWay > 0 && (
                                <span className="v1-site-subline">{t('ledger.transitShort', { count: onTheWay })}</span>
                              )}
                              {site.delivered > 0 && (
                                <span className="v1-site-subline">{t('coord.delivered')}: {site.delivered}</span>
                              )}
                              {isHeld && (
                                <span className="v1-site-subline">
                                  {t('v1.table.minInOneTrip', { min: site.minimum })}
                                </span>
                              )}
                            </div>
                          </TableCell>
                          <TableCell className="num">{site.need}</TableCell>
                          <TableCell className="num">{reservedNow}</TableCell>
                          {activeProposal && !isProposalStale ? (
                            <>
                              <TableCell className="num">{proposalChange?.after ?? reservedNow}</TableCell>
                              {packSize > 1 && (
                                <TableCell className="num">
                                  {Math.floor((proposalChange?.after ?? reservedNow) / packSize)}
                                </TableCell>
                              )}
                              <TableCell className="num">
                                <span
                                  className={
                                    delta > 0
                                      ? 'v1-delta-pos'
                                      : delta < 0
                                        ? 'v1-delta-neg'
                                        : 'muted'
                                  }
                                >
                                  {delta > 0 ? `+${delta}` : delta < 0 ? `−${Math.abs(delta)}` : '0'}
                                </span>
                              </TableCell>
                            </>
                          ) : (
                            <>
                              {packSize > 1 && (
                                <TableCell className="num">{Math.floor(reservedNow / packSize)}</TableCell>
                              )}
                              <TableCell>
                                {isHeld
                                  ? <Badge className="v1-status-pill v1-status-pill--held">{t('v1.status.held')}</Badge>
                                  : isCovered
                                    ? t('v1.status.covered')
                                    : t('v1.status.short')}
                              </TableCell>
                            </>
                          )}
                          <TableCell>
                            <button
                              ref={(el) => {
                                editTriggerRefs.current[site.site] = el;
                              }}
                              type="button"
                              className="v1-btn-secondary"
                              aria-label={t('v1.table.editNeedAria', { site: site.site })}
                              disabled={syncStatus.writesBlocked || editNeedMutation.isPending}
                              onClick={() => {
                                const url = new URL(location.href);
                                url.searchParams.delete('view');
                                url.searchParams.set('site', site.site);
                                pushWorkspaceEntry(url);
                                setActiveNav('allocation');
                                setEditServerError(null);
                                setEditingSite(site);
                              }}
                            >
                              {t('v1.table.editNeedBtn')}
                            </button>
                          </TableCell>
                        </TableRow>
                      );
                    })}
                  </TableBody>
                </Table>
              </div>
            </section>

            {/* Section 3: Allocation Ledger + V3 Export */}
            <LedgerSection
              session={session}
              snapshot={snapshot}
              newestGroupRef={newestLedgerGroupRef}
            />
          </div>
          )}

          {/* Volunteer Capability Links (preserved for E2E & demo sharing) */}
          {session.volunteerLinks && (
            <section className="card" aria-labelledby="links-heading">
              <h2 id="links-heading">{t('coord.linksHeading')}</h2>
              <p className="muted">{t('coord.linksSubtitle')}</p>
              <div className="links-grid">
                {(['v1', 'v2'] as const).map((vol) => {
                  const url = session.volunteerLinks![vol];
                  const label = vol === 'v1' ? 'A' : 'B';
                  return (
                    <article key={vol} className="link-card">
                      <h3>{t('coord.volunteerHeading', { vol: label })}</h3>
                      <QrCode value={url} label={t('coord.qrAlt', { vol: label })} />
                      <div className="btn-row">
                        <button
                          type="button"
                          className="v1-btn-secondary"
                          onClick={() => handleCopyLink(vol, url)}
                        >
                          {copiedRole === vol
                            ? t('coord.copiedBtn')
                            : t('coord.copyLinkBtn', { vol: label })}
                        </button>
                        <a
                          className="v1-btn-secondary"
                          href={url}
                          target="_blank"
                          rel="noopener noreferrer"
                          style={{ textDecoration: 'none', display: 'inline-flex', alignItems: 'center' }}
                        >
                          {t('coord.openTabBtn', { vol: t('role.volunteer', { actor: label }) })}
                        </a>
                      </div>
                    </article>
                  );
                })}
              </div>
            </section>
          )}
        </main>
      </div>

      {editingSite && (
        <EditNeedSheet
          key={editingSite.site}
          visible={visible}
          site={editingSite}
          reservedNow={reservedBySite.get(editingSite.site) ?? 0}
          resource={snapshotResource}
          isSaving={editNeedMutation.isPending}
          serverError={editServerError}
          onDirtyChange={setEditSheetDirty}
          onRestoreFocus={() => setEditFocusSite(editingSite.site)}
          onClose={() => {
            const url = new URL(location.href);
            if (url.searchParams.has('site') && !backWithinWorkspace()) {
              url.searchParams.delete('site');
              replaceWorkspaceEntry(url);
            }
            setEditingSite(null);
            setEditSheetDirty(false);
            setEditServerError(null);
          }}
          onSave={async (siteCode, need) => {
            await editNeedMutation.mutateAsync({ site: siteCode, need });
          }}
        />
      )}

      {visible && showApproveDialog && activeProposal && (
        <ApproveAlertDialog
          bodyText={approveDialogBody}
          isApproving={approveMutation.isPending}
          errorText={approveDialogError}
          onRestoreFocus={() => {
            const target = approveTriggerRef.current ?? approvedHeadingRef.current ?? proposalHeadingRef.current;
            target?.focus();
          }}
          onCancel={() => {
            if (!backWithinWorkspace()) {
              const route = new URL(location.href);
              route.searchParams.delete('confirm');
              replaceWorkspaceEntry(route);
            }
            setShowApproveDialog(false);
            setApproveDialogError(null);
          }}
          onConfirm={() => {
            approveMutation.mutate({
              proposalId: activeProposal.proposalId,
              baseVersion: activeProposal.baseVersion,
            });
          }}
        />
      )}
    </div>
  );
}
