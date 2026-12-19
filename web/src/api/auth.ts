import type { Actor, CreateInitial, CreateRequest } from './types';

export interface VolunteerLinks {
  v1: string;
  v2: string;
}

export interface TabSession {
  roundId: string;
  token: string;
  role: Actor | null;
  expiresAt: string | null;
  volunteerLinks: VolunteerLinks | null;
}

export interface PendingCreateDraft {
  request: CreateRequest;
  coordinatorToken: string;
  volunteerLinks: VolunteerLinks;
}

function bytesToBase64Url(bytes: Uint8Array): string {
  let binary = '';
  for (let i = 0; i < bytes.length; i += 1) {
    binary += String.fromCharCode(bytes[i]!);
  }
  return btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

export function generateSecret(): string {
  const bytes = new Uint8Array(32);
  crypto.getRandomValues(bytes);
  return bytesToBase64Url(bytes);
}

export async function sha256Hex(asciiToken: string): Promise<string> {
  const encoded = new TextEncoder().encode(asciiToken);
  const digest = await crypto.subtle.digest('SHA-256', encoded);
  const bytes = new Uint8Array(digest);
  let hex = '';
  for (let i = 0; i < bytes.length; i += 1) {
    hex += bytes[i]!.toString(16).padStart(2, '0');
  }
  return hex;
}

export function buildVolunteerUrl(roundId: string, token: string): string {
  const invite = new URL(window.location.pathname, window.location.origin);
  invite.hash = new URLSearchParams({ roundId, token }).toString();
  return invite.toString();
}

export async function prepareCreateDraft(initial: CreateInitial): Promise<PendingCreateDraft> {
  const roundId = crypto.randomUUID();
  const coordinatorToken = generateSecret();
  const v1Token = generateSecret();
  const v2Token = generateSecret();

  const [coordinatorHash, v1Hash, v2Hash] = await Promise.all([
    sha256Hex(coordinatorToken),
    sha256Hex(v1Token),
    sha256Hex(v2Token),
  ]);

  return {
    request: {
      roundId,
      tokenHashes: {
        coordinator: coordinatorHash,
        v1: v1Hash,
        v2: v2Hash,
      },
      initial,
    },
    coordinatorToken,
    volunteerLinks: {
      v1: buildVolunteerUrl(roundId, v1Token),
      v2: buildVolunteerUrl(roundId, v2Token),
    },
  };
}

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

let fragmentParsed = false;
let cachedFragmentSession: TabSession | null = null;

/**
 * Parse `#roundId=<id>&token=<secret>` once at startup and clear the fragment
 * via `history.replaceState` before any network call.
 * Memoized so React StrictMode double-invocation does not lose the parsed session.
 */
export function parseAndClearFragmentSession(): TabSession | null {
  if (fragmentParsed) {
    return cachedFragmentSession;
  }
  fragmentParsed = true;

  const rawHash = window.location.hash;
  if (!rawHash || rawHash.length <= 1) {
    cachedFragmentSession = null;
    return null;
  }

  const params = new URLSearchParams(rawHash.slice(1));
  if (!params.has('token') && !params.has('roundId')) return null;
  const cleanUrl = new URL(window.location.href);
  cleanUrl.hash = '';
  window.history.replaceState(window.history.state, '', cleanUrl);

  const roundId = params.get('roundId')?.trim() ?? '';
  const token = params.get('token')?.trim() ?? '';

  if (!UUID_RE.test(roundId) || token.length < 16) {
    cachedFragmentSession = null;
    return null;
  }

  // Older invites created from round setup carried the coordinator's route.
  if (cleanUrl.searchParams.has('screen')) {
    for (const key of ['screen', 'view', 'tab', 'task', 'setup', 'review']) cleanUrl.searchParams.delete(key);
    window.history.replaceState(window.history.state, '', cleanUrl);
  }

  cachedFragmentSession = {
    roundId,
    token,
    role: null,
    expiresAt: null,
    volunteerLinks: null,
  };
  return cachedFragmentSession;
}
