import type {InstallSessionConfirm} from 'sentry/views/authV2/githubInstallSession/types';

export function GithubInstallSessionConfirmFixture(
  overrides: Partial<InstallSessionConfirm> = {}
): InstallSessionConfirm {
  return {
    stage: 'confirm',
    githubAccount: 'example-gh',
    organization: {name: 'Example Org', slug: 'org-slug'},
    userCode: 'ABCD-EFGH',
    creator: {name: 'Carl Creator', email: 'creator@example.com'},
    createdByAgent: false,
    connectedOrganizations: [],
    ...overrides,
  };
}
