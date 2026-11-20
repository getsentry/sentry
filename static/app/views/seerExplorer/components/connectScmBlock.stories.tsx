import {Fragment, useEffect, useState} from 'react';
import type {ReactNode} from 'react';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';

import {Container} from '@sentry/scraps/layout';
import {PictureInPictureProvider} from '@sentry/scraps/pictureInPicture';

import * as Storybook from 'sentry/stories';
import {OrganizationContext} from 'sentry/utils/organizationContext';
import {useOrganization} from 'sentry/utils/useOrganization';
import type {PendingUserInput} from 'sentry/views/seerExplorer/types';

import {ConnectScmBlock} from './connectScmBlock';

interface RepoAccess {
  connectedAccounts: string[];
  status: string;
}

/** Answers the popup's repo access check with `access`, or never when it's null. */
class RepoAccessQueryClient extends QueryClient {
  access: RepoAccess | null;

  constructor(access: RepoAccess | null) {
    super({defaultOptions: {queries: {retry: false}}});
    this.access = access;
  }

  override defaultQueryOptions: QueryClient['defaultQueryOptions'] = options => {
    const defaulted = super.defaultQueryOptions(options);
    const access = this.access;
    const queryFn = () =>
      access ? Promise.resolve({json: access, headers: {}}) : new Promise(() => {});
    return {...defaulted, queryFn: queryFn as never};
  };
}

// A story can't wait out the popup's 10 minutes of checking, so TimedOut makes timers of a
// minute or more fire right away while its children's effects run, which is when the popup
// starts that timer. React runs sibling effects in order, so ShortenLongTimers' effect runs
// before them and RestoreTimers' effect after.
const realSetTimeout = window.setTimeout.bind(window);

function ShortenLongTimers() {
  useEffect(() => {
    window.setTimeout = ((handler: TimerHandler, timeout?: number, ...args: unknown[]) =>
      realSetTimeout(
        handler,
        timeout !== undefined && timeout >= 60_000 ? 0 : timeout,
        ...args
      )) as typeof window.setTimeout;
  }, []);
  return null;
}

function RestoreTimers() {
  useEffect(() => {
    window.setTimeout = realSetTimeout;
  }, []);
  return null;
}

function TimedOut({children}: {children: ReactNode}) {
  return (
    <Fragment>
      <ShortenLongTimers />
      {children}
      <RestoreTimers />
    </Fragment>
  );
}

const REQUEST_BUTTONS = new Set(['Connect source control', 'Request installation']);

function Example({
  failureReason,
  status,
  connectedAccounts = [],
  asMember = false,
  repoName = 'acme-labs/app',
}: {
  failureReason: string;
  /** Null to keep the check from ever answering. */
  status: string | null;
  /** Show it to someone who can't install integrations. */
  asMember?: boolean;
  connectedAccounts?: string[];
  /** Null for a list of repos that came back empty. */
  repoName?: string | null;
}) {
  const [queryClient] = useState(
    () => new RepoAccessQueryClient(status ? {status, connectedAccounts} : null)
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

  // As if it had checked for 10 minutes without getting an answer.
  story("Couldn't check", () => (
    <TimedOut>
      <Example failureReason="repo_not_in_sentry" status={null} />
    </TimedOut>
  ));

  // As if it had checked for 10 minutes and Seer still couldn't access the repo.
  story('Stopped checking', () => (
    <TimedOut>
      <Example failureReason="repo_not_in_sentry" status="repo_not_in_sentry" />
    </TimedOut>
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
