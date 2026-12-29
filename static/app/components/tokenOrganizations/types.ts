/** An organization that the user can give a token or an application access to. */
export interface TokenOrganizationOption {
  id: string;
  name: string;
  slug: string;
  /** Whether the user has to complete SSO before choosing the organization. */
  ssoRequired: boolean;
}
