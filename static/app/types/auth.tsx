import type {ReactNode} from 'react';

import type {Field} from 'sentry/components/forms/types';

import type {ControlSiloOrganization} from './controlSiloOrganization';

export type AuthenticatorDevice = {
  authId: string;
  key_handle: string;
  name: string;
  timestamp?: string;
};

interface BaseAuthenticator extends Partial<Omit<EnrolledAuthenticator, 'createdAt'>> {
  /**
   * Allows multiple enrollments to authenticator
   */
  allowMultiEnrollment: boolean;
  /**
   * Allows authenticator's secret to be rotated without disabling
   */
  allowRotationInPlace: boolean;
  canValidateOtp: boolean;
  codes: string[];
  /**
   * String to display on button for additional information about authenticator
   */
  configureButton: string;
  createdAt: string | null;
  /**
   * Description of the authenticator
   */
  description: string;
  devices: AuthenticatorDevice[];
  /**
   * New enrollments of this 2FA interface are not allowed
   */
  disallowNewEnrollment: boolean;
  /**
   * String used to display on button for user as CTA to enroll
   */
  enrollButton: string;
  /**
   * Is this used as a backup interface?
   */
  isBackupInterface: boolean;
  /**
   * Is user enrolled to this authenticator
   */
  isEnrolled: boolean;
  lastUsedAt: string | null;
  /**
   * Display name for the authenticator
   */
  name: string;
  /**
   * String to display on button for user to remove authenticator
   */
  removeButton: string | null;
  rotationWarning: string | null;
  status: string;
  /**
   * The form configuration for the authenticator is present during enrollment
   */
  form?: Field[];
  phone?: string;
  secret?: string;
}

export interface TotpAuthenticator extends BaseAuthenticator {
  id: 'totp';
  qrcode: string;
}

export interface SmsAuthenticator extends BaseAuthenticator {
  id: 'sms';
}

export interface U2fAuthenticator extends BaseAuthenticator {
  challenge: ChallengeData;
  id: 'u2f';
}
export interface RecoveryAuthenticator extends BaseAuthenticator {
  id: 'recovery';
}

export type Authenticator =
  | TotpAuthenticator
  | SmsAuthenticator
  | U2fAuthenticator
  | RecoveryAuthenticator;

interface RegisterRequest {
  appId: string;
  challenge: string;
  version: string;
}

interface SignRequest extends RegisterRequest {
  keyHandle: string;
}

interface RegisteredKey {
  appId: string;
  keyHandle: string;
  transports: Array<'bt' | 'ble' | 'nfc' | 'usb'>;
  version: string;
}

export type ChallengeData = {
  // will have only authenticateRequest or registerRequest
  authenticateRequests: SignRequest;
  registerRequests: RegisterRequest;
  registeredKeys: RegisteredKey[];
  webAuthnAuthenticationData: string | undefined;
  // for WebAuthn register
  webAuthnRegisterData: string | undefined;
};

type EnrolledAuthenticator = {
  authId: string;
  createdAt: string;
  lastUsedAt: string | null;
  name: string;
};

/**
 * This is an authenticator that a user is enrolled in
 */
export type UserEnrolledAuthenticator = {
  dateCreated: EnrolledAuthenticator['createdAt'];
  dateUsed: EnrolledAuthenticator['lastUsedAt'];
  id: EnrolledAuthenticator['authId'];
  name: EnrolledAuthenticator['name'];
  type: Authenticator['id'];
};

/**
 * A login button beyond the built-in providers, supplied by getsentry.
 */
type SocialLoginProvider = {
  iconUrl: string;
  key: string;
  label: string;
  loginLink: string;
};

/**
 * XXX(ts): This actually all comes from getsentry. We should definitely
 * refactor this into a more proper 'hook' mechanism in the future
 * @public
 */
export type AuthConfig = {
  canRegister: boolean;
  hasNewsletter: boolean;
  pendingMfa: {
    mfaMethods: Array<{id: 'recovery' | 'sms' | 'totp' | 'u2f'}>;
    mfaRequired: true;
  } | null;
  serverHostname: string;
  githubLoginLink?: string;
  googleLoginLink?: string;
  loginBannerMarkdown?: string;
  signupUrl?: string;
  singleOrganizationSlug?: string;
  socialLoginProviders?: SocialLoginProvider[];
  vstsLoginLink?: string;
  warning?: string;
};

export type AuthConfigResponse = AuthConfig | {nextUri: string};

export type SignupSecondaryAction = (state: {isSubmitting: boolean}) => ReactNode;

export type SignupResult =
  | {nextUrl: string}
  | {pendingVerification: true; verifyUrl: string};

/**
 * Where a signup started, recorded with the new account for attribution.
 */
export type SignupAttribution = {referrer: string; href?: string; referrerUrl?: string};

// Users can have SSO providers of their own (social login with github)
// and organizations can have SSO configuration for SAML/google domain/okta.
// https://github.com/getsentry/sentry/pull/52469#discussion_r1258387880
export type AuthProvider = {key: string; name: string; requiredFeature: string};

export type OrganizationAuthProvider = {
  default_role: string;
  id: string;
  login_url: string;
  pending_links_count: number;
  provider_name: string;
  require_link: boolean;
  scim_enabled: boolean;
};

export enum UserIdentityCategory {
  SOCIAL_IDENTITY = 'social-identity',
  GLOBAL_IDENTITY = 'global-identity',
  ORG_IDENTITY = 'org-identity',
  GITHUB_COPILOT_IDENTITY = 'github-copilot-identity',
}

export enum UserIdentityStatus {
  CAN_DISCONNECT = 'can_disconnect',
  NEEDED_FOR_GLOBAL_AUTH = 'needed_for_global_auth',
  NEEDED_FOR_ORG_AUTH = 'needed_for_org_auth',
}

type UserIdentityProvider = {key: string; name: string; iconUrl?: string | null};

/**
 * UserIdentityConfig is used in Account Identities
 */
export type UserIdentityConfig = {
  category: UserIdentityCategory;
  dateAdded: string | null;
  dateSynced: string | null;
  dateVerified: string | null;
  id: string;
  isLogin: boolean;
  name: string;
  organization: ControlSiloOrganization | null;
  provider: UserIdentityProvider;
  status: UserIdentityStatus;
};
