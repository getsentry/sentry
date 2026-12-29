/** An organization that the user can give a token or an application access to. */
export interface TokenOrganizationOption {
  id: string;
  name: string;
  slug: string;
  /** Where to complete SSO before choosing the organization. */
  ssoLoginUrl: string | null;
}
