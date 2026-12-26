import {Fragment, useState} from 'react';
import {css, useTheme} from '@emotion/react';

import {CollectionHeader} from '@sentry/scraps/collectionHeader';
import {Container, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {PageFiltersContainer} from 'sentry/components/pageFilters/container';
import {useLocation} from 'sentry/utils/useLocation';
import {TOP_BAR_HEIGHT_CSS_VAR} from 'sentry/views/navigation/constants';

const demoFilterKeys = {status: {key: 'status', name: 'status', predefined: true}};

const demoStatuses = () => Promise.resolve(['open', 'resolved']);

const demoSortOptions = [
  {label: 'Most recent', value: 'recent'},
  {label: 'Oldest first', value: 'oldest'},
];

export function IssueCollectionExample() {
  const [query, setQuery] = useState('status:open');
  const [sort, setSort] = useState('recent');
  const [notice, setNotice] = useState('');

  return (
    <PageFiltersContainer disablePersistence>
      <CollectionHeader
        label="Issue explorer controls"
        filters={{projects: {}, environments: {}, date: {}}}
        search={{
          type: 'query',
          config: {
            initialQuery: query,
            placeholder: 'Search issues',
            filterKeys: demoFilterKeys,
            getTagValues: demoStatuses,
            searchSource: 'stories',
            onSearch: setQuery,
          },
        }}
        sort={{
          label: 'Sort by',
          value: sort,
          options: demoSortOptions,
          onChange: setSort,
        }}
        primaryAction={{
          type: 'button',
          label: 'Save view',
          onPress: () => setNotice('View saved'),
        }}
      />
      {notice && (
        <Text as="p" role="status">
          {notice}
        </Text>
      )}
    </PageFiltersContainer>
  );
}

export function AutomationTabsExample() {
  const location = useLocation();
  const activeKey = location.hash === '#automation-runs' ? 'runs' : 'automations';

  return (
    <CollectionHeader
      label="Automation controls"
      tabs={{
        type: 'links',
        activeKey,
        items: [
          {key: 'automations', label: 'Automations', to: '#automation-list'},
          {key: 'runs', label: 'Runs', to: '#automation-runs'},
        ],
      }}
      primaryAction={{type: 'link', label: 'Create automation', to: '#create-automation'}}
    />
  );
}

export function InvestigationSearchExample() {
  const [query, setQuery] = useState('');
  const [sort, setSort] = useState('recent');

  return (
    <Fragment>
      <CollectionHeader
        label="Investigation controls"
        search={{
          type: 'text',
          query,
          placeholder: 'Search investigations',
          onSearch: setQuery,
        }}
        sort={{
          label: 'Sort by',
          value: sort,
          options: demoSortOptions,
          onChange: setSort,
        }}
      />
      <Text as="p" role="status" variant="muted">
        {query ? `Query: ${query}` : 'All investigations'}
      </Text>
    </Fragment>
  );
}

export function ClassifierActionsExample() {
  const [notice, setNotice] = useState('');

  return (
    <Fragment>
      <CollectionHeader
        label="Classifier controls"
        actions={[
          {id: 'docs', type: 'link', label: 'View docs', to: '#actions'},
          {
            id: 'refresh',
            type: 'button',
            label: 'Refresh',
            onPress: () => setNotice('List refreshed'),
          },
        ]}
        primaryAction={{
          type: 'menu',
          label: 'Create classifier',
          items: [
            {
              key: 'span',
              label: 'Span classifier',
              onAction: () => setNotice('Span classifier selected'),
            },
            {
              key: 'log',
              label: 'Log classifier',
              onAction: () => setNotice('Log classifier selected'),
            },
          ],
        }}
      />
      {notice && (
        <Text as="p" role="status">
          {notice}
        </Text>
      )}
    </Fragment>
  );
}

export function StickyCollectionExample({sticky = true}) {
  const theme = useTheme();
  const label = sticky ? 'Sticky by default' : 'Sticky disabled';

  return (
    <Container
      aria-label={label}
      borderColor="primary"
      height="180px"
      overflowY="auto"
      role="region"
      tabIndex={0}
      css={css`
        ${TOP_BAR_HEIGHT_CSS_VAR}: 40px;
      `}
    >
      <Container
        background="secondary"
        height="40px"
        padding="sm md"
        position="sticky"
        top="0"
        style={{zIndex: theme.zIndex.sidebarPanel - 1}}
      >
        <Text bold>{label}</Text>
      </Container>
      <CollectionHeader
        label={`${label} collection controls`}
        sticky={sticky}
        search={{
          type: 'text',
          query: '',
          placeholder: 'Search monitors',
          onSearch: () => {},
        }}
      />
      <Stack gap="md" padding="lg">
        {[
          'Checkout uptime',
          'API error rate',
          'Background jobs',
          'Mobile builds',
          'Queue latency',
          'Data sync',
        ].map(name => (
          <Text key={name} as="p">
            {name}
          </Text>
        ))}
      </Stack>
    </Container>
  );
}
