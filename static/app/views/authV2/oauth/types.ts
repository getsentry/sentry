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

/** An organization that requires SSO before an application can be approved for it. */
export interface OAuthOrganizationSso extends OAuthOrganization {
  isComplete: boolean;
  loginUrl: string;
}

export interface AuthorizationConsent {
  hasExistingConsent: boolean;
  organizationOptions: OAuthOrganization[];
  stage: 'consent';
  transactionId: string;
  organizationSso?: OAuthOrganizationSso[];
}

export interface DeviceConsent {
  organizationOptions: OAuthOrganization[];
  stage: 'consent';
  userCode: string;
  organizationSso?: OAuthOrganizationSso[];
}

export type DeviceContext = (OAuthContext & {userCode: string}) | {stage: 'codeEntry'};
export type OAuthDecision = 'approve' | 'deny';
export type AuthorizationParameters = Record<string, string>;

export interface ConsentDecision {
  op: OAuthDecision;
  selectedOrganizationId?: string;
}

export interface DeviceCompletion {
  stage: 'approved' | 'denied';
}
