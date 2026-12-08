import {Global} from '@emotion/react';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {UserFixture} from 'sentry-fixture/user';

import {Container} from '@sentry/scraps/layout';
import {Overlay} from '@sentry/scraps/overlay';

import {Body} from 'sentry/components/hovercard';

import {PeopleList} from './peopleList';

const client = new QueryClient({defaultOptions: {queries: {gcTime: Infinity}}});

describe('Issue details people', () => {
  it.snapshot(
    'participants and viewers',
    () => (
      <QueryClientProvider client={client}>
        {/* The snapshot harness omits the avatar positioning from shared-components.css. */}
        <Global styles={{'.avatar': {position: 'relative', display: 'inline-block'}}} />
        <Container width="280px">
          <Overlay>
            <Body>
              <PeopleList
                participating={[
                  UserFixture({name: 'Alex Reed', email: 'alex@example.com'}),
                ]}
                viewers={[
                  UserFixture({
                    id: '2',
                    name: 'Sam Lee',
                    email: 'sam@example.com',
                    lastSeen: new Date(Date.now() - 7_200_000).toISOString(),
                  }),
                ]}
              />
            </Body>
          </Overlay>
        </Container>
      </QueryClientProvider>
    ),
    {viewport: 320}
  );
});
