export interface OAuthApplication {
  clientId: string;
  homepageUrl: string | null;
  name: string;
  privacyUrl: string | null;
  requiresOrgLevelAccess: boolean;
  termsUrl: string | null;
}

export interface OAuthContext {
  application: OAuthApplication;
  permissionGroups: Array<{
    actions: string[];
    description: string | null;
    label: string;
    resource: string;
    scopes: string[];
    accessDescriptions?: Record<string, string>;
  }>;
  permissions: string[];
  scopes: string[];
  stage: 'context';
}

export interface OAuthRedirect {
  redirectUrl: string;
  stage: 'redirect';
}

/** prompt=login: the session must sign in again before consent is prepared. */
export interface OAuthReauthentication {
  stage: 'reauthenticate';
}

export interface OAuthOrganization {
  id: string;
  name: string;
  slug: string;
}

/** The organizations that an application's tokens can access. */
interface ConsentOrganizations {
  /** What the user chose before, or null when they haven't chosen yet. */
  selectedIds: string[] | null;
}

export interface AuthorizationConsent {
  hasExistingConsent: boolean;
  organizationOptions: OAuthOrganization[];
  stage: 'consent';
  transactionId: string;
  /** Missing while people can't choose organizations. */
  tokenOrganizations?: ConsentOrganizations | null;
}

export interface DeviceConsent {
  organizationOptions: OAuthOrganization[];
  stage: 'consent';
  userCode: string;
  tokenOrganizations?: ConsentOrganizations | null;
}

export type DeviceContext = (OAuthContext & {userCode: string}) | {stage: 'codeEntry'};
export type OAuthDecision = 'approve' | 'deny';
export type AuthorizationParameters = Record<string, string>;

export interface ConsentDecision extends ChosenOrganizations {
  op: OAuthDecision;
}

export interface ChosenOrganizations {
  organizationIds?: string[];
  selectedOrganizationId?: string;
}

export interface DeviceCompletion {
  stage: 'approved' | 'denied';
}
