export interface InstallSessionOrganization {
  name: string;
  slug: string;
}

interface InstallSessionAccounts {
  githubAccount: string;
  organization: InstallSessionOrganization;
}

export interface InstallSessionConfirm extends InstallSessionAccounts {
  connectedOrganizations: InstallSessionOrganization[];
  createdByAgent: boolean;
  /** The email is null if it isn't verified. */
  creator: {email: string | null; name: string} | null;
  stage: 'confirm';
  userCode: string;
}

export interface InstallSessionProgress extends InstallSessionAccounts {
  stage: 'github' | 'linking' | 'elsewhere';
}

export interface InstallSessionResult extends InstallSessionAccounts {
  detail: string | null;
  githubLogin: string | null;
  isConnected: boolean;
  stage: 'result';
  status: 'completed' | 'denied' | 'needs_owner_approval' | 'failed' | 'expired';
}

export type InstallSessionPage =
  | {redirectUrl: string; stage: 'redirect'}
  | InstallSessionConfirm
  | InstallSessionProgress
  | InstallSessionResult;
