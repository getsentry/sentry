import {MemoryRouter} from 'react-router';

import {Container, ContainerQueryContext} from '@sentry/scraps/layout';
import {Table} from '@sentry/scraps/table';
import {Text} from '@sentry/scraps/text';

import {TagDetailsTable} from './tagDetailsTable';

describe('TagDetailsTable', () => {
  describe.each([
    {viewport: 400, breakpoint: '2xs'},
    {viewport: 480, breakpoint: 'xs'},
    {viewport: 800, breakpoint: 'xl'},
  ] as const)('container width $viewport', ({viewport, breakpoint}) => {
    it.snapshot(
      'column visibility',
      () => (
        <MemoryRouter>
          <Text as="div">
            <Container containerType="inline-size" background="primary">
              {/* SSR does not run the container measurement effect. */}
              <ContainerQueryContext value={breakpoint}>
                <TagDetailsTable sort="count" getSortLocation={() => '/tags/'}>
                  {[
                    {value: 'user@example.com', count: 75, share: '75%'},
                    {value: 'another@example.com', count: 25, share: '25%'},
                  ].map(row => (
                    <Table.Row key={row.value}>
                      <Table.RowCell>{row.value}</Table.RowCell>
                      <Table.RowCell>
                        <Text ellipsis variant="inherit">
                          2 hours ago
                        </Text>
                      </Table.RowCell>
                      <Table.RowCell justify="end">{row.count}</Table.RowCell>
                      <Table.RowCell justify="end">{row.share}</Table.RowCell>
                      <Table.RowCell />
                    </Table.Row>
                  ))}
                </TagDetailsTable>
              </ContainerQueryContext>
            </Container>
          </Text>
        </MemoryRouter>
      ),
      {viewport, tags: {area: 'core'}}
    );
  });
});
