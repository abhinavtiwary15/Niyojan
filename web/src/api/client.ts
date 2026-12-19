import type {
  ActionBody,
  CreatedResponse,
  CreateRequest,
  EditBody,
  ErrorEnvelope,
  EventsResponse,
  Proposal,
  Receipt,
  Snapshot,
  VersionBody,
} from './types';

export const CLIENT_TIMEOUT_MS = 12_000;

export function getApiBaseUrl(): string {
  const configured = import.meta.env.VITE_API_BASE_URL as string | undefined;
  return (configured && configured.trim().length > 0 ? configured.trim() : '/v1').replace(/\/+$/, '');
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly requestId: string | null;
  readonly isTimeout: boolean;
  readonly isNetwork: boolean;
  readonly retryAfterSeconds: number | null;

  constructor(opts: {
    status: number;
    code: string;
    message: string;
    requestId?: string | null;
    isTimeout?: boolean;
    isNetwork?: boolean;
    retryAfterSeconds?: number | null;
  }) {
    super(opts.message);
    this.name = 'ApiError';
    this.status = opts.status;
    this.code = opts.code;
    this.requestId = opts.requestId ?? null;
    this.isTimeout = opts.isTimeout ?? false;
    this.isNetwork = opts.isNetwork ?? false;
    this.retryAfterSeconds = opts.retryAfterSeconds ?? null;
  }

  get isUncertainOutcome(): boolean {
    return (
      this.isTimeout ||
      this.isNetwork ||
      this.status === 502 ||
      this.status === 503 ||
      this.status === 504 ||
      this.status === 429
    );
  }

  get isTerminalAuthOrRound(): boolean {
    return this.status === 401 || this.status === 403 || this.status === 404 || this.status === 410;
  }
}

function parseRetryAfter(header: string | null): number | null {
  if (!header) return null;
  const trimmed = header.trim();
  const parsed = Number(trimmed);
  if (Number.isFinite(parsed) && parsed >= 0) {
    return Math.ceil(parsed);
  }
  const dateMs = Date.parse(trimmed);
  if (Number.isFinite(dateMs)) {
    return Math.max(0, Math.ceil((dateMs - Date.now()) / 1000));
  }
  return null;
}

export async function requestJson<T>(opts: {
  method: 'GET' | 'POST' | 'PUT' | 'PATCH';
  path: string;
  token?: string;
  idempotencyKey?: string;
  body?: unknown;
  signal?: AbortSignal;
}): Promise<T> {
  const url = `${getApiBaseUrl()}${opts.path}`;
  const controller = new AbortController();
  let timedOut = false;

  const timer = window.setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, CLIENT_TIMEOUT_MS);

  const onExternalAbort = () => {
    controller.abort();
  };

  if (opts.signal) {
    if (opts.signal.aborted) {
      window.clearTimeout(timer);
      throw new DOMException('Aborted', 'AbortError');
    }
    opts.signal.addEventListener('abort', onExternalAbort, { once: true });
  }

  const headers: Record<string, string> = {
    Accept: 'application/json',
  };
  if (opts.token) {
    headers['Authorization'] = `Bearer ${opts.token}`;
  }
  if (opts.idempotencyKey) {
    headers['Idempotency-Key'] = opts.idempotencyKey;
  }
  if (opts.body !== undefined) {
    headers['Content-Type'] = 'application/json';
  }

  try {
    const response = await fetch(url, {
      method: opts.method,
      headers,
      body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
      signal: controller.signal,
      cache: 'no-store',
    });

    const text = await response.text();
    let parsed: unknown = null;
    if (text.length > 0) {
      try {
        parsed = JSON.parse(text);
      } catch {
        parsed = null;
      }
    }

    if (!response.ok) {
      const retryAfterSeconds = parseRetryAfter(response.headers.get('Retry-After'));
      if (parsed && typeof parsed === 'object' && 'code' in parsed && 'message' in parsed) {
        const env = parsed as ErrorEnvelope;
        throw new ApiError({
          status: response.status,
          code: env.code,
          message: env.message,
          requestId: typeof env.requestId === 'string' ? env.requestId : null,
          retryAfterSeconds,
        });
      }
      throw new ApiError({
        status: response.status,
        code: `HTTP_${response.status}`,
        message: response.statusText || `Request failed with status ${response.status}`,
        retryAfterSeconds,
      });
    }

    return parsed as T;
  } catch (err) {
    if (err instanceof ApiError) {
      throw err;
    }
    if (err instanceof DOMException && err.name === 'AbortError') {
      if (timedOut) {
        throw new ApiError({
          status: 0,
          code: 'TIMEOUT',
          message: 'Request timed out after 12 seconds. You can safely retry.',
          isTimeout: true,
        });
      }
      throw err;
    }
    throw new ApiError({
      status: 0,
      code: 'NETWORK_ERROR',
      message: 'Network error. Check your connection and retry.',
      isNetwork: true,
    });
  } finally {
    window.clearTimeout(timer);
    if (opts.signal) {
      opts.signal.removeEventListener('abort', onExternalAbort);
    }
  }
}

export const apiClient = {
  createRound(body: CreateRequest, signal?: AbortSignal): Promise<CreatedResponse> {
    return requestJson<CreatedResponse>({
      method: 'POST',
      path: '/rounds',
      body,
      signal,
    });
  },

  getSnapshot(roundId: string, token: string, signal?: AbortSignal): Promise<Snapshot> {
    return requestJson<Snapshot>({
      method: 'GET',
      path: `/rounds/${encodeURIComponent(roundId)}`,
      token,
      signal,
    });
  },

  getLedger(
    roundId: string,
    token: string,
    beforeVersion?: number,
    signal?: AbortSignal,
  ): Promise<EventsResponse> {
    const query =
      beforeVersion !== undefined ? `?beforeVersion=${encodeURIComponent(String(beforeVersion))}` : '';
    return requestJson<EventsResponse>({
      method: 'GET',
      path: `/rounds/${encodeURIComponent(roundId)}/ledger${query}`,
      token,
      signal,
    });
  },

  editNeed(
    roundId: string,
    token: string,
    site: string,
    body: EditBody,
    idempotencyKey: string,
  ): Promise<Receipt> {
    return requestJson<Receipt>({
      method: 'PUT',
      path: `/rounds/${encodeURIComponent(roundId)}/needs/${encodeURIComponent(site)}`,
      token,
      idempotencyKey,
      body,
    });
  },

  createProposal(
    roundId: string,
    token: string,
    body: VersionBody,
    idempotencyKey: string,
  ): Promise<Proposal> {
    return requestJson<Proposal>({
      method: 'POST',
      path: `/rounds/${encodeURIComponent(roundId)}/proposals`,
      token,
      idempotencyKey,
      body,
    });
  },

  approveProposal(
    roundId: string,
    token: string,
    proposalId: string,
    body: VersionBody,
    idempotencyKey: string,
  ): Promise<Receipt> {
    return requestJson<Receipt>({
      method: 'POST',
      path: `/rounds/${encodeURIComponent(roundId)}/proposals/${encodeURIComponent(proposalId)}/approve`,
      token,
      idempotencyKey,
      body,
    });
  },

  claimLoad(
    roundId: string,
    token: string,
    loadId: string,
    body: ActionBody,
    idempotencyKey: string,
  ): Promise<Receipt> {
    return requestJson<Receipt>({
      method: 'POST',
      path: `/rounds/${encodeURIComponent(roundId)}/loads/${encodeURIComponent(loadId)}/claim`,
      token,
      idempotencyKey,
      body,
    });
  },

  pickupLoad(
    roundId: string,
    token: string,
    loadId: string,
    body: ActionBody,
    idempotencyKey: string,
  ): Promise<Receipt> {
    return requestJson<Receipt>({
      method: 'POST',
      path: `/rounds/${encodeURIComponent(roundId)}/loads/${encodeURIComponent(loadId)}/pickup`,
      token,
      idempotencyKey,
      body,
    });
  },

  deliverLoad(
    roundId: string,
    token: string,
    loadId: string,
    body: ActionBody,
    idempotencyKey: string,
  ): Promise<Receipt> {
    return requestJson<Receipt>({
      method: 'POST',
      path: `/rounds/${encodeURIComponent(roundId)}/loads/${encodeURIComponent(loadId)}/deliver`,
      token,
      idempotencyKey,
      body,
    });
  },

  returnLoad(
    roundId: string,
    token: string,
    loadId: string,
    body: ActionBody,
    idempotencyKey: string,
  ): Promise<Receipt> {
    return requestJson<Receipt>({
      method: 'POST',
      path: `/rounds/${encodeURIComponent(roundId)}/loads/${encodeURIComponent(loadId)}/return`,
      token,
      idempotencyKey,
      body,
    });
  },

  acknowledgeLoad(
    roundId: string,
    token: string,
    loadId: string,
    body: ActionBody,
    idempotencyKey: string,
    signal?: AbortSignal,
  ): Promise<Receipt> {
    return requestJson<Receipt>({
      method: 'POST',
      path: `/rounds/${encodeURIComponent(roundId)}/loads/${encodeURIComponent(loadId)}/acknowledge`,
      token,
      idempotencyKey,
      body,
      signal,
    });
  },
};
