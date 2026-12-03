import {ApiTokenFixture} from 'sentry-fixture/apiToken';

import {Text} from '@sentry/scraps/text';

import {SimpleTable} from 'sentry/components/tables/simpleTable';

import {API_TOKEN_COLUMNS, ApiTokenRow} from './apiTokenRow';

describe('ApiTokenRow', () => {
  describe.each([360, 640])('container width %s', viewport => {
    it.snapshot(
      'keeps cell content readable when columns are narrow',
      () => (
        <Text as="div">
          <SimpleTable scrollable columns={API_TOKEN_COLUMNS}>
            {['example-token-name', ''].map(name => (
              <ApiTokenRow
                key={name}
                onRemove={() => {}}
                token={ApiTokenFixture({
                  name,
                  dateCreated: '2018-01-12T22:58:00Z',
                  scopes: ['event:read', 'org:integrations', 'project:releases'],
                  tokenLastCharacters: 'a1b2',
                })}
              />
            ))}
          </SimpleTable>
        </Text>
      ),
      {viewport}
    );
  });
});
