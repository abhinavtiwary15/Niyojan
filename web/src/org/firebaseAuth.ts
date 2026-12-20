import { getApps, initializeApp, type FirebaseApp } from 'firebase/app';
import {
  connectAuthEmulator,
  createUserWithEmailAndPassword,
  getAuth,
  GoogleAuthProvider,
  isSignInWithEmailLink,
  onAuthStateChanged,
  sendEmailVerification,
  sendPasswordResetEmail,
  sendSignInLinkToEmail,
  signInWithEmailAndPassword,
  signInWithEmailLink,
  signInWithPopup,
  signOut,
  type Auth,
  type User,
} from 'firebase/auth';

const PENDING_EMAIL_KEY = 'niyojan.org.pendingEmail';
const TEST_SESSION_KEY = 'niyojan.org.testIdentity';

export interface OrgAuthUser {
  uid: string;
  email: string;
  emailVerified: boolean;
  mode: 'firebase' | 'test';
}

interface FirebaseEnvConfig {
  apiKey: string;
  authDomain: string;
  projectId: string;
  appId?: string;
}

function readFirebaseConfig(): FirebaseEnvConfig | null {
  const apiKey = (import.meta.env.VITE_FIREBASE_API_KEY as string | undefined)?.trim() ?? '';
  const authDomain = (import.meta.env.VITE_FIREBASE_AUTH_DOMAIN as string | undefined)?.trim() ?? '';
  const projectId = (import.meta.env.VITE_FIREBASE_PROJECT_ID as string | undefined)?.trim() ?? '';
  const appId = (import.meta.env.VITE_FIREBASE_APP_ID as string | undefined)?.trim() || undefined;
  if (!apiKey || !authDomain || !projectId) {
    return null;
  }
  return { apiKey, authDomain, projectId, appId };
}

export function isFirebaseConfigured(): boolean {
  return readFirebaseConfig() !== null;
}

let cachedApp: FirebaseApp | null = null;
let cachedAuth: Auth | null = null;

function getFirebaseAuthInstance(): Auth | null {
  const cfg = readFirebaseConfig();
  if (!cfg) return null;
  if (!cachedApp) {
    cachedApp = getApps()[0] ?? initializeApp(cfg);
  }
  if (!cachedAuth) {
    cachedAuth = getAuth(cachedApp);
    if (import.meta.env.DEV && import.meta.env.VITE_FIREBASE_AUTH_EMULATOR === 'true' && cfg.projectId.startsWith('demo-')) {
      connectAuthEmulator(cachedAuth, 'http://127.0.0.1:9099', { disableWarnings: true });
    }
  }
  return cachedAuth;
}

// ---------------------------------------------------------------------------
// Local / CI Test Identity (strictly disabled when Firebase config is set)
// ---------------------------------------------------------------------------

interface StoredTestIdentity {
  user: OrgAuthUser;
  token: string;
}

const testListeners = new Set<(user: OrgAuthUser | null) => void>();

function readStoredTestIdentity(): StoredTestIdentity | null {
  if (isFirebaseConfigured()) return null;
  try {
    const raw = window.sessionStorage.getItem(TEST_SESSION_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as StoredTestIdentity;
    if (
      parsed &&
      typeof parsed.token === 'string' &&
      parsed.token.length > 0 &&
      parsed.user &&
      typeof parsed.user.uid === 'string' &&
      typeof parsed.user.email === 'string'
    ) {
      return parsed;
    }
  } catch {
    // Ignore storage errors
  }
  return null;
}

function writeStoredTestIdentity(identity: StoredTestIdentity | null): void {
  try {
    if (!identity) {
      window.sessionStorage.removeItem(TEST_SESSION_KEY);
    } else {
      window.sessionStorage.setItem(TEST_SESSION_KEY, JSON.stringify(identity));
    }
  } catch {
    // Ignore storage errors
  }
  const nextUser = identity ? identity.user : null;
  for (const listener of testListeners) {
    listener(nextUser);
  }
}

function decodeTestTokenPayload(token: string): { uid?: string; email?: string; email_verified?: boolean } | null {
  try {
    const parts = token.split('.');
    if (parts.length < 2) return null;
    const b64 = parts[1]!.replace(/-/g, '+').replace(/_/g, '/');
    const padded = b64.padEnd(Math.ceil(b64.length / 4) * 4, '=');
    return JSON.parse(atob(padded)) as { uid?: string; email?: string; email_verified?: boolean };
  } catch {
    return null;
  }
}

export function signInWithTestToken(rawToken: string): OrgAuthUser {
  if (isFirebaseConfigured()) {
    throw new Error('Local test identity is disabled when Firebase is configured.');
  }
  const token = rawToken.trim();
  if (!token) {
    throw new Error('A signed test token is required.');
  }
  const claims = decodeTestTokenPayload(token);
  const uid = claims?.uid && claims.uid.trim() ? claims.uid.trim() : 'test-user';
  const email = claims?.email && claims.email.trim() ? claims.email.trim() : 'test@niyojan.local';
  const user: OrgAuthUser = {
    uid,
    email,
    emailVerified: claims?.email_verified !== false,
    mode: 'test',
  };
  writeStoredTestIdentity({ user, token });
  return user;
}

// ---------------------------------------------------------------------------
// Unified Org Auth API
// ---------------------------------------------------------------------------

function requireFirebaseAuth(): Auth {
  const auth = getFirebaseAuthInstance();
  if (!auth) throw new Error('Firebase is not configured.');
  return auth;
}

function toOrgAuthUser(user: User): OrgAuthUser {
  return { uid: user.uid, email: user.email ?? '', emailVerified: user.emailVerified, mode: 'firebase' };
}

export async function signInOrgWithGoogle(): Promise<void> {
  await signInWithPopup(requireFirebaseAuth(), new GoogleAuthProvider());
}

export async function signInOrgWithPassword(email: string, password: string): Promise<void> {
  await signInWithEmailAndPassword(requireFirebaseAuth(), email.trim(), password);
}

export async function registerOrgWithPassword(email: string, password: string): Promise<void> {
  const { user } = await createUserWithEmailAndPassword(requireFirebaseAuth(), email.trim(), password);
  await sendEmailVerification(user);
}

export async function resetOrgPassword(email: string): Promise<void> {
  await sendPasswordResetEmail(requireFirebaseAuth(), email.trim());
}

export async function resendOrgVerification(): Promise<void> {
  const user = requireFirebaseAuth().currentUser;
  if (!user) throw new Error('No signed-in user.');
  await sendEmailVerification(user);
}

export async function refreshOrgVerification(): Promise<OrgAuthUser> {
  const user = requireFirebaseAuth().currentUser;
  if (!user) throw new Error('No signed-in user.');
  await user.reload();
  await user.getIdToken(true);
  return toOrgAuthUser(user);
}

export function clearFirebaseEmailLinkParams(): void {
  if (typeof window === 'undefined') return;
  const url = new URL(window.location.href);
  let changed = false;
  for (const key of ['apiKey', 'oobCode', 'mode', 'lang', 'continueUrl']) {
    if (url.searchParams.has(key)) {
      url.searchParams.delete(key);
      changed = true;
    }
  }
  if (changed) {
    window.history.replaceState(null, '', url.toString());
  }
}

export function hasPendingEmailSignInLink(): boolean {
  const auth = getFirebaseAuthInstance();
  if (!auth || typeof window === 'undefined') return false;
  return isSignInWithEmailLink(auth, window.location.href);
}

export function getSavedPendingEmail(): string {
  try {
    return window.localStorage.getItem(PENDING_EMAIL_KEY) ?? '';
  } catch {
    return '';
  }
}

export async function sendOrgSignInEmailLink(email: string): Promise<void> {
  const auth = getFirebaseAuthInstance();
  if (!auth) {
    throw new Error('Firebase is not configured.');
  }
  const trimmed = email.trim();
  if (!trimmed) {
    throw new Error('Email is required.');
  }
  const redirectUrl = new URL(window.location.href);
  redirectUrl.searchParams.set('screen', 'org');
  redirectUrl.hash = '';

  await sendSignInLinkToEmail(auth, trimmed, {
    url: redirectUrl.toString(),
    handleCodeInApp: true,
  });
  try {
    window.localStorage.setItem(PENDING_EMAIL_KEY, trimmed);
  } catch {
    // Ignore storage errors
  }
}

export async function completeOrgEmailLinkSignIn(explicitEmail?: string): Promise<OrgAuthUser> {
  const auth = getFirebaseAuthInstance();
  if (!auth) {
    throw new Error('Firebase is not configured.');
  }
  const href = window.location.href;
  if (!isSignInWithEmailLink(auth, href)) {
    throw new Error('No email sign-in link found in the current URL.');
  }
  const email = (explicitEmail ?? getSavedPendingEmail()).trim();
  if (!email) {
    throw new Error('EMAIL_REQUIRED_FOR_LINK');
  }
  const cred = await signInWithEmailLink(auth, email, href);
  try {
    window.localStorage.removeItem(PENDING_EMAIL_KEY);
  } catch {
    // Ignore storage errors
  }
  clearFirebaseEmailLinkParams();
  return {
    uid: cred.user.uid,
    email: cred.user.email ?? email,
    emailVerified: cred.user.emailVerified,
    mode: 'firebase',
  };
}

export function subscribeOrgAuthState(cb: (user: OrgAuthUser | null) => void): () => void {
  const auth = getFirebaseAuthInstance();
  if (!auth) {
    testListeners.add(cb);
    cb(readStoredTestIdentity()?.user ?? null);
    return () => {
      testListeners.delete(cb);
    };
  }
  return onAuthStateChanged(auth, (fbUser) => {
    if (!fbUser) {
      cb(null);
      return;
    }
    cb(toOrgAuthUser(fbUser));
  });
}

export async function getOrgBearerToken(forceRefresh = false): Promise<string | null> {
  const auth = getFirebaseAuthInstance();
  if (!auth) {
    return readStoredTestIdentity()?.token ?? null;
  }
  const current = auth.currentUser;
  if (!current) return null;
  return await current.getIdToken(forceRefresh);
}

export async function signOutOrg(): Promise<void> {
  const auth = getFirebaseAuthInstance();
  if (!auth) {
    writeStoredTestIdentity(null);
    return;
  }
  await signOut(auth);
}
