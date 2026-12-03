import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {OrganizationFixture} from 'sentry-fixture/organization';

import {Container} from '@sentry/scraps/layout';

import {OrganizationContext} from 'sentry/utils/organizationContext';

import {TeamSelector} from './teamSelector';

describe('TeamSelector', () => {
  it.snapshot('shows the avatar placeholder with no team selected', () => (
    <QueryClientProvider
      client={new QueryClient({defaultOptions: {queries: {gcTime: Infinity}}})}
    >
      <OrganizationContext value={OrganizationFixture()}>
        <Container padding="md" background="primary">
          <Container width="200px">
            <TeamSelector
              aria-label="Team"
              size="sm"
              value={null}
              isLoading={false}
              onChange={() => {}}
            />
          </Container>
        </Container>
      </OrganizationContext>
    </QueryClientProvider>
  ));
});
