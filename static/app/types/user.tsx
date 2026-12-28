import type {UserEnrolledAuthenticator} from './auth';
import type {Avatar, Scope} from './core';

/**
 * Avatars are a more primitive version of User.
 */
export type AvatarUser = {
  email: string;
  id: string;
  ip_address: string;
  name: string;
  username: string;
  avatar?: Avatar;
  avatarUrl?: string;
  ip?: string;
  // Compatibility shim with EventUser serializer
  ipAddress?: string;
  lastSeen?: string;
  options?: {avatarType: Avatar['avatarType']};
};

export enum StacktraceOrder {
  DEFAULT = -1, // Equivalent to `MOST_RECENT_FIRST`
  MOST_RECENT_LAST = 1,
  MOST_RECENT_FIRST = 2,
}

export interface User extends Omit<AvatarUser, 'options'> {
  canReset2fa: boolean;
  dateJoined: string;
  emails: Array<{email: string; id: string; is_verified: boolean}>;
  flags: {newsletter_consent_prompt: boolean};
  has2fa: boolean;
  hasPasswordAuth: boolean;
  identities: any[];
  isActive: boolean;
  isAuthenticated: boolean;
  isManaged: boolean;
  isStaff: boolean;
  isSuperuser: boolean;
  isSuspended: boolean;
  lastActive: string;
  lastLogin: string;
  options: {
    avatarType: Avatar['avatarType'];
    clock24Hours: boolean;
    defaultIssueEvent: 'recommended' | 'latest' | 'oldest';
    language: string;
    prefersIssueDetailsStreamlinedUI: boolean | null;
    stacktraceOrder: StacktraceOrder;
    theme: 'system' | 'light' | 'dark';
    timezone: string;
    themeVariantDark?: 'default' | 'ash' | 'midnight';
  };
  permissions: Set<string>;
  authenticators?: UserEnrolledAuthenticator[];
}

// XXX(epurkhiser): we should understand how this is diff from User['emails]
// above
export type UserEmail = {email: string; isPrimary: boolean; isVerified: boolean};

/**
 * API tokens and Api Applications.
 */
// See src/sentry/api/serializers/models/apitoken.py for the differences based on application
interface BaseApiToken {
  dateCreated: string;
  expiresAt: string;
  id: string;
  name: string;
  scopes: Scope[];
  state: string;
}

/**
 * An organization the user belongs to that requires SSO, and whether a token can access it.
 */
export interface TokenSsoOrganization {
  id: string;
  name: string;
  slug: string;
  /**
   * - `legacy`: it can for now, but it isn't authorized
   * - `replace`: it can't, and only a new token can be authorized
   */
  status: 'authorized' | 'legacy' | 'unauthorized' | 'replace';
}

// API Tokens should not be using and storing the token values in the application, as the tokens are secrets.
export interface InternalAppApiToken extends BaseApiToken {
  application: null;
  refreshToken: string;
  tokenLastCharacters: string;
  ssoOrganizations?: TokenSsoOrganization[];
}

// We include the token for new API tokens
export interface NewInternalAppApiToken extends InternalAppApiToken {
  token: string;
}

export type ApiApplication = {
  allowedOrigins: string[];
  clientID: string;
  clientSecret: string | null;
  homepageUrl: string | null;
  id: string;
  /**
   * Whether this is a public client (no client_secret).
   * Public clients are used for CLIs, native apps, and SPAs that
   * cannot securely store a client secret (RFC 6749 §2.1).
   */
  isPublic: boolean;
  name: string;
  privacyUrl: string | null;
  redirectUris: string[];
  termsUrl: string | null;
  // Remove the optional marker after June 1, 2026 once the backend field is deployed everywhere.
  dateCreated?: string;
};

export type OrgAuthToken = {
  dateCreated: Date;
  id: string;
  name: string;
  scopes: string[];
  dateLastUsed?: Date;
  projectLastUsedId?: string;
  tokenLastCharacters?: string;
};

// Used in user session history.
export type InternetProtocol = {
  countryCode: string | null;
  firstSeen: string;
  id: string;
  ipAddress: string;
  lastSeen: string;
  regionCode: string | null;
};
