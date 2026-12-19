import type { components } from '../../../contracts/generated/api';

export type OrgRole = components['schemas']['OrgRole'];
export type OrgMemberStatus = components['schemas']['OrgMemberStatus'];
export type OrgWorkspace = components['schemas']['OrgWorkspace'];
export type OrgWorkspaceSummary = components['schemas']['OrgWorkspaceSummary'];
export type OrgWorkspacesResponse = components['schemas']['OrgWorkspacesResponse'];
export type OrgWorkspaceMembershipResponse = components['schemas']['OrgWorkspaceMembershipResponse'];
export type CreateOrgWorkspaceBody = components['schemas']['CreateOrgWorkspaceRequest'];

export type OrgMember = components['schemas']['OrgMember'];
export type OrgMembersResponse = components['schemas']['OrgMembersResponse'];
export type OrgMemberResponse = components['schemas']['OrgMemberResponse'];
export type UpdateOrgMemberBody = components['schemas']['UpdateOrgMemberRequest'];

export type OrgInvite = components['schemas']['OrgInvite'];
export type CreateOrgInviteBody = components['schemas']['CreateOrgInviteRequest'];
export type CreateOrgInviteResponse = components['schemas']['CreateOrgInviteResponse'];
export type AcceptOrgInviteBody = components['schemas']['AcceptOrgInviteRequest'];

export type LocationKind = components['schemas']['OrgLocationType'];
export type OrgVariant = components['schemas']['OrgVariant'];
export type IntakeCondition = components['schemas']['OrgIntakeCondition'];
export type RequestUrgency = components['schemas']['OrgUrgency'];
export type OrgRequestStatus = components['schemas']['OrgRequestStatus'];
export type OrgTripStatus = components['schemas']['OrgTripStatus'];

export type OrgLocation = components['schemas']['OrgLocation'];
export type OrgLocationsResponse = components['schemas']['OrgLocationsResponse'];
export type OrgLocationResponse = components['schemas']['OrgLocationResponse'];
export type CreateOrgLocationBody = components['schemas']['CreateOrgLocationRequest'];

export type InventoryBalance = components['schemas']['OrgInventoryBalance'];
export type OrgInventoryResponse = components['schemas']['OrgInventoryResponse'];
export type OrgInventoryBalanceResponse = components['schemas']['OrgInventoryBalanceResponse'];
export type RecordIntakeBody = components['schemas']['OrgIntakeRequest'];

export type RequestLine = components['schemas']['OrgRequestLine'];
export type OrgRequest = components['schemas']['OrgRequest'];
export type OrgRequestsResponse = components['schemas']['OrgRequestsResponse'];
export type OrgRequestResponse = components['schemas']['OrgRequestResponse'];
export type CreateOrgRequestBody = components['schemas']['CreateOrgRequestPayload'];
export type UpdateOrgRequestBody = components['schemas']['UpdateOrgRequestPayload'];
export type CloseOrgRequestBody = components['schemas']['CloseOrgRequestPayload'];

export type TripLineInput = components['schemas']['OrgTripLineInput'];
export type TripLine = components['schemas']['OrgTripLine'];
export type OrgTrip = components['schemas']['OrgTrip'];
export type OrgTripsResponse = components['schemas']['OrgTripsResponse'];
export type OrgTripResponse = components['schemas']['OrgTripResponse'];
export type CreateOrgTripBody = components['schemas']['CreateOrgTripPayload'];

export type PickupMatch = components['schemas']['OrgHubMatch'];
export type PickupMatchesResponse = components['schemas']['OrgRequestMatchesResponse'];

export type DeliverTripBody = components['schemas']['DeliverOrgTripPayload'];
export type ReceiptTripBody = components['schemas']['ReceiptOrgTripPayload'];
export type ReconcileTripBody = components['schemas']['ReconcileOrgTripPayload'];

export type OrgExceptionItem = components['schemas']['OrgExceptionItem'];
export type OrgExceptionsResponse = components['schemas']['OrgExceptionsResponse'];
export type OrgHandoverExportResponse = components['schemas']['OrgHandoverExportResponse'];
