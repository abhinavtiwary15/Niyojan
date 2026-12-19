import { requestJson } from '../api/client';
import type {
  AcceptOrgInviteBody,
  CloseOrgRequestBody,
  CreateOrgInviteBody,
  CreateOrgInviteResponse,
  CreateOrgLocationBody,
  CreateOrgRequestBody,
  CreateOrgTripBody,
  CreateOrgWorkspaceBody,
  DeliverTripBody,
  OrgExceptionsResponse,
  OrgHandoverExportResponse,
  OrgInventoryBalanceResponse,
  OrgInventoryResponse,
  OrgLocationResponse,
  OrgLocationsResponse,
  OrgMemberResponse,
  OrgMembersResponse,
  OrgRequestResponse,
  OrgRequestsResponse,
  OrgTripResponse,
  OrgTripsResponse,
  OrgWorkspaceMembershipResponse,
  OrgWorkspacesResponse,
  PickupMatchesResponse,
  ReceiptTripBody,
  ReconcileTripBody,
  RecordIntakeBody,
  UpdateOrgMemberBody,
  UpdateOrgRequestBody,
} from './orgTypes';

export const orgClient = {
  listWorkspaces(token: string, signal?: AbortSignal): Promise<OrgWorkspacesResponse> {
    return requestJson<OrgWorkspacesResponse>({
      method: 'GET',
      path: '/org/workspaces',
      token,
      signal,
    });
  },

  createWorkspace(
    token: string,
    body: CreateOrgWorkspaceBody,
    idempotencyKey: string,
    signal?: AbortSignal,
  ): Promise<OrgWorkspaceMembershipResponse> {
    return requestJson<OrgWorkspaceMembershipResponse>({
      method: 'POST',
      path: '/org/workspaces',
      token,
      idempotencyKey,
      body,
      signal,
    });
  },

  createInvite(
    token: string,
    orgId: string,
    body: CreateOrgInviteBody,
    idempotencyKey: string,
    signal?: AbortSignal,
  ): Promise<CreateOrgInviteResponse> {
    return requestJson<CreateOrgInviteResponse>({
      method: 'POST',
      path: `/org/workspaces/${encodeURIComponent(orgId)}/invites`,
      token,
      idempotencyKey,
      body,
      signal,
    });
  },

  acceptInvite(
    token: string,
    body: AcceptOrgInviteBody,
    idempotencyKey: string,
    signal?: AbortSignal,
  ): Promise<OrgWorkspaceMembershipResponse> {
    return requestJson<OrgWorkspaceMembershipResponse>({
      method: 'POST',
      path: '/org/invites/accept',
      token,
      idempotencyKey,
      body,
      signal,
    });
  },

  listMembers(
    token: string,
    orgId: string,
    signal?: AbortSignal,
  ): Promise<OrgMembersResponse> {
    return requestJson<OrgMembersResponse>({
      method: 'GET',
      path: `/org/workspaces/${encodeURIComponent(orgId)}/members`,
      token,
      signal,
    });
  },

  updateMember(
    token: string,
    orgId: string,
    uid: string,
    body: UpdateOrgMemberBody,
    idempotencyKey: string,
    signal?: AbortSignal,
  ): Promise<OrgMemberResponse> {
    return requestJson<OrgMemberResponse>({
      method: 'PATCH',
      path: `/org/workspaces/${encodeURIComponent(orgId)}/members/${encodeURIComponent(uid)}`,
      token,
      idempotencyKey,
      body,
      signal,
    });
  },

  listLocations(
    token: string,
    orgId: string,
    signal?: AbortSignal,
  ): Promise<OrgLocationsResponse> {
    return requestJson<OrgLocationsResponse>({
      method: 'GET',
      path: `/org/workspaces/${encodeURIComponent(orgId)}/locations`,
      token,
      signal,
    });
  },

  createLocation(
    token: string,
    orgId: string,
    body: CreateOrgLocationBody,
    idempotencyKey: string,
    signal?: AbortSignal,
  ): Promise<OrgLocationResponse> {
    return requestJson<OrgLocationResponse>({
      method: 'POST',
      path: `/org/workspaces/${encodeURIComponent(orgId)}/locations`,
      token,
      idempotencyKey,
      body,
      signal,
    });
  },

  listInventory(
    token: string,
    orgId: string,
    signal?: AbortSignal,
  ): Promise<OrgInventoryResponse> {
    return requestJson<OrgInventoryResponse>({
      method: 'GET',
      path: `/org/workspaces/${encodeURIComponent(orgId)}/inventory`,
      token,
      signal,
    });
  },

  recordIntake(
    token: string,
    orgId: string,
    locationId: string,
    body: RecordIntakeBody,
    idempotencyKey: string,
    signal?: AbortSignal,
  ): Promise<OrgInventoryBalanceResponse> {
    return requestJson<OrgInventoryBalanceResponse>({
      method: 'POST',
      path: `/org/workspaces/${encodeURIComponent(orgId)}/locations/${encodeURIComponent(locationId)}/intake`,
      token,
      idempotencyKey,
      body,
      signal,
    });
  },

  listRequests(
    token: string,
    orgId: string,
    signal?: AbortSignal,
  ): Promise<OrgRequestsResponse> {
    return requestJson<OrgRequestsResponse>({
      method: 'GET',
      path: `/org/workspaces/${encodeURIComponent(orgId)}/requests`,
      token,
      signal,
    });
  },

  createRequest(
    token: string,
    orgId: string,
    body: CreateOrgRequestBody,
    idempotencyKey: string,
    signal?: AbortSignal,
  ): Promise<OrgRequestResponse> {
    return requestJson<OrgRequestResponse>({
      method: 'POST',
      path: `/org/workspaces/${encodeURIComponent(orgId)}/requests`,
      token,
      idempotencyKey,
      body,
      signal,
    });
  },

  updateRequest(
    token: string,
    orgId: string,
    requestId: string,
    body: UpdateOrgRequestBody,
    idempotencyKey: string,
    signal?: AbortSignal,
  ): Promise<OrgRequestResponse> {
    return requestJson<OrgRequestResponse>({
      method: 'PUT',
      path: `/org/workspaces/${encodeURIComponent(orgId)}/requests/${encodeURIComponent(requestId)}`,
      token,
      idempotencyKey,
      body,
      signal,
    });
  },

  closeRequest(
    token: string,
    orgId: string,
    requestId: string,
    body: CloseOrgRequestBody,
    idempotencyKey: string,
    signal?: AbortSignal,
  ): Promise<OrgRequestResponse> {
    return requestJson<OrgRequestResponse>({
      method: 'POST',
      path: `/org/workspaces/${encodeURIComponent(orgId)}/requests/${encodeURIComponent(requestId)}/close`,
      token,
      idempotencyKey,
      body,
      signal,
    });
  },

  listTrips(
    token: string,
    orgId: string,
    signal?: AbortSignal,
  ): Promise<OrgTripsResponse> {
    return requestJson<OrgTripsResponse>({
      method: 'GET',
      path: `/org/workspaces/${encodeURIComponent(orgId)}/trips`,
      token,
      signal,
    });
  },

  createTrip(
    token: string,
    orgId: string,
    body: CreateOrgTripBody,
    idempotencyKey: string,
    signal?: AbortSignal,
  ): Promise<OrgTripResponse> {
    return requestJson<OrgTripResponse>({
      method: 'POST',
      path: `/org/workspaces/${encodeURIComponent(orgId)}/trips`,
      token,
      idempotencyKey,
      body,
      signal,
    });
  },

  cancelTrip(
    token: string,
    orgId: string,
    tripId: string,
    idempotencyKey: string,
    signal?: AbortSignal,
  ): Promise<OrgTripResponse> {
    return requestJson<OrgTripResponse>({
      method: 'POST',
      path: `/org/workspaces/${encodeURIComponent(orgId)}/trips/${encodeURIComponent(tripId)}/cancel`,
      token,
      idempotencyKey,
      body: {},
      signal,
    });
  },

  getRequestMatches(
    token: string,
    orgId: string,
    requestId: string,
    params?: { capacity?: number; windowStart?: string; windowEnd?: string },
    signal?: AbortSignal,
  ): Promise<PickupMatchesResponse> {
    const query = new URLSearchParams();
    if (params?.capacity !== undefined) query.set('capacity', String(params.capacity));
    if (params?.windowStart) query.set('windowStart', params.windowStart);
    if (params?.windowEnd) query.set('windowEnd', params.windowEnd);
    const qs = query.toString();
    return requestJson<PickupMatchesResponse>({
      method: 'GET',
      path: `/org/workspaces/${encodeURIComponent(orgId)}/requests/${encodeURIComponent(requestId)}/matches${qs ? `?${qs}` : ''}`,
      token,
      signal,
    });
  },

  claimTrip(
    token: string,
    orgId: string,
    tripId: string,
    body: { claimTtlMinutes?: number },
    idempotencyKey: string,
    signal?: AbortSignal,
  ): Promise<OrgTripResponse> {
    return requestJson<OrgTripResponse>({
      method: 'POST',
      path: `/org/workspaces/${encodeURIComponent(orgId)}/trips/${encodeURIComponent(tripId)}/claim`,
      token,
      idempotencyKey,
      body,
      signal,
    });
  },

  pickupTrip(
    token: string,
    orgId: string,
    tripId: string,
    body: { revision?: number },
    idempotencyKey: string,
    signal?: AbortSignal,
  ): Promise<OrgTripResponse> {
    return requestJson<OrgTripResponse>({
      method: 'POST',
      path: `/org/workspaces/${encodeURIComponent(orgId)}/trips/${encodeURIComponent(tripId)}/pickup`,
      token,
      idempotencyKey,
      body,
      signal,
    });
  },

  releaseExpiredTrip(
    token: string,
    orgId: string,
    tripId: string,
    idempotencyKey: string,
    signal?: AbortSignal,
  ): Promise<OrgTripResponse> {
    return requestJson<OrgTripResponse>({
      method: 'POST',
      path: `/org/workspaces/${encodeURIComponent(orgId)}/trips/${encodeURIComponent(tripId)}/release-expired`,
      token,
      idempotencyKey,
      body: {},
      signal,
    });
  },

  acknowledgeTrip(
    token: string,
    orgId: string,
    tripId: string,
    body: { revision: number },
    idempotencyKey: string,
    signal?: AbortSignal,
  ): Promise<OrgTripResponse> {
    return requestJson<OrgTripResponse>({
      method: 'POST',
      path: `/org/workspaces/${encodeURIComponent(orgId)}/trips/${encodeURIComponent(tripId)}/acknowledge`,
      token,
      idempotencyKey,
      body,
      signal,
    });
  },

  deliverTrip(
    token: string,
    orgId: string,
    tripId: string,
    body: DeliverTripBody,
    idempotencyKey: string,
    signal?: AbortSignal,
  ): Promise<OrgTripResponse> {
    return requestJson<OrgTripResponse>({
      method: 'POST',
      path: `/org/workspaces/${encodeURIComponent(orgId)}/trips/${encodeURIComponent(tripId)}/deliver`,
      token,
      idempotencyKey,
      body,
      signal,
    });
  },

  receiptTrip(
    token: string,
    orgId: string,
    tripId: string,
    body: ReceiptTripBody,
    idempotencyKey: string,
    signal?: AbortSignal,
  ): Promise<OrgTripResponse> {
    return requestJson<OrgTripResponse>({
      method: 'POST',
      path: `/org/workspaces/${encodeURIComponent(orgId)}/trips/${encodeURIComponent(tripId)}/receipt`,
      token,
      idempotencyKey,
      body,
      signal,
    });
  },

  reconcileTrip(
    token: string,
    orgId: string,
    tripId: string,
    body: ReconcileTripBody,
    idempotencyKey: string,
    signal?: AbortSignal,
  ): Promise<OrgTripResponse> {
    return requestJson<OrgTripResponse>({
      method: 'POST',
      path: `/org/workspaces/${encodeURIComponent(orgId)}/trips/${encodeURIComponent(tripId)}/reconcile`,
      token,
      idempotencyKey,
      body,
      signal,
    });
  },

  getExceptions(
    token: string,
    orgId: string,
    signal?: AbortSignal,
  ): Promise<OrgExceptionsResponse> {
    return requestJson<OrgExceptionsResponse>({
      method: 'GET',
      path: `/org/workspaces/${encodeURIComponent(orgId)}/exceptions`,
      token,
      signal,
    });
  },

  getHandoverExport(
    token: string,
    orgId: string,
    signal?: AbortSignal,
  ): Promise<OrgHandoverExportResponse> {
    return requestJson<OrgHandoverExportResponse>({
      method: 'GET',
      path: `/org/workspaces/${encodeURIComponent(orgId)}/handover-export`,
      token,
      signal,
    });
  },
};
