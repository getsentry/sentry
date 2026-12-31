import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {GithubInstallSessionConfirmFixture} from 'sentry-fixture/githubInstallSession';

import {Container} from '@sentry/scraps/layout';

import {OAuthLayout} from 'sentry/views/authV2/oauth/oauthLayout';

import {ConfirmStep} from './confirmStep';
import {DecisionForm} from './decisionForm';
import {getResultTitle, ResultStep} from './resultStep';
import type {InstallSessionResult} from './types';

// The organization avatar looks up its image.
const queryClient = new QueryClient({defaultOptions: {queries: {gcTime: Infinity}}});

describe('GithubInstallSession', () => {
  it.snapshot.each(['first-connection', 'already-connected', 'long-names'] as const)(
    'confirm-%s',
    variant => {
      const longName = 'an-account-name-that-is-as-long-as-allowed';
      const page = GithubInstallSessionConfirmFixture({
        connectedOrganizations:
          variant === 'already-connected'
            ? [
                {name: 'My Company', slug: 'my-company'},
                {name: 'My Side Project', slug: 'my-side-project'},
              ]
            : [],
        ...(variant === 'long-names' && {
          githubAccount: longName,
          organization: {name: `${longName}-${longName}`, slug: longName},
        }),
      });
      return (
        <QueryClientProvider client={queryClient}>
          <Container background="primary" padding="xl" width="432px">
            <OAuthLayout title="Connect GitHub">
              <ConfirmStep page={page} />
              <DecisionForm csrfToken="" sessionId="session-id" disabled={false} />
            </OAuthLayout>
          </Container>
        </QueryClientProvider>
      );
    }
  );

  it.snapshot.each<InstallSessionResult['status']>([
    'completed',
    'needs_owner_approval',
    'denied',
    'failed',
  ])('result-%s', status => {
    const page: InstallSessionResult = {
      stage: 'result',
      status,
      detail: status === 'completed' ? null : 'What happened, and what to do next.',
      githubAccount: 'example-gh',
      organization: {name: 'Example Org', slug: 'org-slug'},
      isConnected: status === 'completed',
      githubLogin: status === 'failed' ? 'octocat' : null,
    };
    return (
      <QueryClientProvider client={queryClient}>
        <Container background="primary" padding="xl" width="432px">
          <OAuthLayout title={getResultTitle(page)}>
            <ResultStep page={page} />
          </OAuthLayout>
        </Container>
      </QueryClientProvider>
    );
  });
});
