import {useState} from 'react';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';

import {Container} from '@sentry/scraps/layout';
import {PictureInPictureProvider} from '@sentry/scraps/pictureInPicture';

import * as Storybook from 'sentry/stories';
import {safeParseQueryKey} from 'sentry/utils/api/apiQueryKey';
import {OrganizationContext} from 'sentry/utils/organizationContext';
import {useOrganization} from 'sentry/utils/useOrganization';
import type {PendingUserInput} from 'sentry/views/seerExplorer/types';

import {ConnectScmBlock} from './connectScmBlock';

interface RepoAccess {
  connectedAccounts: string[];
  status: string;
}

/**
 * Answers the popup's repo access check with `access`, or never when it's null, and its lookup of
 * the organization's integrations with a GitHub integration on `githubAccount`, or none.
 */
class RepoAccessQueryClient extends QueryClient {
  access: RepoAccess | null | 'error';
  githubAccount: string | undefined;

  constructor(access: RepoAccess | null | 'error', githubAccount: string | undefined) {
    super({defaultOptions: {queries: {retry: false}}});
    this.access = access;
    this.githubAccount = githubAccount;
  }

  override defaultQueryOptions: QueryClient['defaultQueryOptions'] = options => {
    const defaulted = super.defaultQueryOptions(options);
    const access = this.access;
    const githubAccount = this.githubAccount;
    const url = options.queryKey ? safeParseQueryKey(options.queryKey)?.url : undefined;
    if (url?.endsWith('/integrations/')) {
      const integrations = githubAccount
        ? [
            {
              status: 'active',
              domainName: `github.com/${githubAccount}`,
              externalId: '123',
              accountType: 'Organization',
              provider: {key: 'github'},
            },
          ]
        : [];
      const integrationsFn = () => Promise.resolve({json: integrations, headers: {}});
      return {...defaulted, queryFn: integrationsFn as never};
    }
    const queryFn = () =>
      access === 'error'
        ? Promise.reject(new Error('The check failed'))
        : access
          ? Promise.resolve({json: access, headers: {}})
          : new Promise(() => {});
    return {...defaulted, queryFn: queryFn as never};
  };
}

const REQUEST_BUTTONS = new Set([
  'Connect source control',
  'Request installation',
  'Request access',
]);

function Example({
  failureReason,
  status,
  connectedAccounts = [],
  asMember = false,
  githubAccount,
  repoName = 'acme-labs/app',
}: {
  failureReason: string;
  /** Null to keep the check from ever answering. */
  status: string | null;
  /** Show it to someone who can't install integrations. */
  asMember?: boolean;
  connectedAccounts?: string[];
  /** The account a GitHub integration is installed on, if any. */
  githubAccount?: string;
  /** Null for a list of repos that came back empty. */
  repoName?: string | null;
}) {
  const [queryClient] = useState(
    () =>
      new RepoAccessQueryClient(
        status === 'error' ? 'error' : status ? {status, connectedAccounts} : null,
        githubAccount
      )
  );
  const pendingInput: PendingUserInput = {
    id: `story-${failureReason}-${status}-${repoName}`,
    input_type: 'connect_scm',
    data: {repo_name: repoName, failure_reason: failureReason},
  };

  const organization = useOrganization();
  const viewerOrganization = asMember
    ? {
        ...organization,
        access: organization.access.filter(scope => scope !== 'org:integrations'),
      }
    : organization;

  return (
    <OrganizationContext.Provider value={viewerOrganization}>
      <QueryClientProvider client={queryClient}>
        <PictureInPictureProvider>
          <Container
            width="420px"
            borderColor="primary"
            radius="md"
            padding="lg 0"
            onClickCapture={event => {
              const clicked =
                event.target instanceof Element
                  ? event.target.closest('a, button')
                  : null;
              if (
                clicked &&
                (clicked.tagName === 'A' ||
                  REQUEST_BUTTONS.has(clicked.textContent?.trim() ?? ''))
              ) {
                event.preventDefault();
                event.stopPropagation();
              }
            }}
          >
            <ConnectScmBlock pendingInput={pendingInput} respondToUserInput={() => {}} />
          </Container>
        </PictureInPictureProvider>
      </QueryClientProvider>
    </OrganizationContext.Provider>
  );
}

export default Storybook.story('ConnectScmBlock', story => {
  story('Checking', () => <Example failureReason="repo_not_in_sentry" status={null} />);

  story("Couldn't check", () => (
    <Example failureReason="repo_not_in_sentry" status="error" />
  ));

  story('No source control connected', () => (
    <Example failureReason="no_scm_integration" status="no_scm_integration" />
  ));

  story("The repo's account isn't connected", () => (
    <Example
      failureReason="scm_account_not_connected"
      status="scm_account_not_connected"
      connectedAccounts={['acme-corp', 'my-group/sub']}
    />
  ));

  story("The repo isn't in Sentry", () => (
    <Example
      failureReason="repo_not_in_sentry"
      status="repo_not_in_sentry"
      githubAccount="acme-labs"
    />
  ));

  story("The repo isn't in Sentry, and its account isn't on GitHub", () => (
    <Example failureReason="repo_not_in_sentry" status="repo_not_in_sentry" />
  ));

  story("Sentry can't tell what's wrong", () => (
    <Example failureReason="no_scm_integration" status="unknown" />
  ));

  story('A member, with no source control connected', () => (
    <Example failureReason="no_scm_integration" status="no_scm_integration" asMember />
  ));

  story("A member, when the repo's account isn't connected", () => (
    <Example
      failureReason="scm_account_not_connected"
      status="scm_account_not_connected"
      connectedAccounts={['acme-corp', 'my-group/sub']}
      asMember
    />
  ));

  story("A member, when the repo isn't in Sentry", () => (
    <Example failureReason="repo_not_in_sentry" status="repo_not_in_sentry" asMember />
  ));

  // A list of repos came back empty because no source control is connected: there's no repo.
  story('No repos, no source control connected', () => (
    <Example
      failureReason="no_scm_integration"
      status="no_scm_integration"
      repoName={null}
    />
  ));

  story('No repos, a member', () => (
    <Example
      failureReason="no_scm_integration"
      status="no_scm_integration"
      repoName={null}
      asMember
    />
  ));

  story('No repos, getting them', () => (
    <Example failureReason="no_scm_integration" status="repos_syncing" repoName={null} />
  ));
});
