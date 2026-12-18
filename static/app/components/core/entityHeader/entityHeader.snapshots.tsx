import {MemoryRouter} from 'react-router';
import {PlatformIcon} from 'platformicons';

import {DateTimeProvider} from '@sentry/scraps/dateTime';
import type {EntityHeaderProps} from '@sentry/scraps/entityHeader';
import {EntityHeader} from '@sentry/scraps/entityHeader';

/**
 * No case here carries an avatar, and none should until the harness loads the
 * app's global stylesheet. `Avatar` sizes itself through `.avatar` in
 * `shared-components.less`, which supplies the `position: relative` its
 * absolutely positioned SVG needs; the harness injects only fonts and
 * extracted emotion, so the avatar escapes its box and renders enormous. It
 * also wants a `QueryClientProvider`, which the harness does not give either.
 */

const props: EntityHeaderProps = {
  title: {type: 'text', label: 'Replay user', value: 'anonymous@example.com'},
  metadata: {
    label: 'Replay properties',
    items: [
      {label: 'Started at', type: 'text', value: 'Feb 11, 2026 10:56 CET'},
      {
        label: 'Browser',
        type: 'text',
        value: 'Chrome',
        secondary: {label: 'version', value: '144.0.0'},
      },
      {
        label: 'Operating system',
        type: 'text',
        value: 'Windows',
        secondary: {label: 'version', value: '>=10'},
      },
    ],
  },
  stats: {
    label: 'Replay stats',
    items: [
      {label: 'Dead Clicks', value: 0},
      {label: 'Rage Clicks', value: 2},
      {label: 'Errors', value: 1},
    ],
  },
};

// Only sizes on the container scale type-check, so a header can only be capped
// to a width a body column can share.
const maxWidths = {
  token: '2xl',
  // @ts-expect-error The cap is a single size, not a responsive object.
  responsive: {zero: '2xl', xl: '3xl'},
  // @ts-expect-error Leave the prop out to keep the content full width.
  none: 'none',
  // @ts-expect-error Free CSS values are not on the container scale.
  cssValue: '960px',
  // @ts-expect-error A 0px cap is meaningless.
  zero: 'zero',
} satisfies Record<string, EntityHeaderProps['maxWidth']>;

const toolNames = [
  'search_flights',
  'book_hotel',
  'get_weather',
  'convert_currency',
  'translate',
  'find_restaurants',
  'rent_car',
  'check_visa',
  'plan_route',
  'send_itinerary',
];

function ToolsHeader({maxVisible}: {maxVisible?: {md: number; zero: number}}) {
  return (
    <EntityHeader
      title={{type: 'text', label: 'Conversation', value: 'Trip planning'}}
      metadata={{
        label: 'Conversation properties',
        items: [
          {label: 'Model', type: 'text', value: 'gpt-5', mode: 'full'},
          {
            label: 'Tools',
            type: 'list',
            mode: 'full',
            maxVisible,
            items: toolNames.map(name => ({
              key: name,
              type: 'text',
              value: name,
              variant: name === 'book_hotel' ? 'danger' : undefined,
            })),
          },
          {label: 'Started at', type: 'text', value: '2h ago'},
        ],
      }}
    />
  );
}

describe('EntityHeader', () => {
  // The stats sit beside the title above the `xl` container breakpoint (768px)
  // and drop below the metadata under it. The header establishes its own query
  // container at full width, so the viewport drives the reflow here.
  it.snapshot('stacked', () => <EntityHeader {...props} />, {
    viewport: 480,
    tags: {layout: 'stacked', area: 'core'},
  });

  it.snapshot('side-by-side', () => <EntityHeader {...props} />, {
    viewport: 900,
    tags: {layout: 'side-by-side', area: 'core'},
  });

  // The content is capped to 896px and centered, while the band's background
  // and border still span the page.
  it.snapshot('max width', () => <EntityHeader {...props} maxWidth={maxWidths.token} />, {
    viewport: 1280,
    tags: {layout: 'max-width', area: 'core'},
  });

  // Below the cap nothing changes: this should match `stacked`.
  it.snapshot(
    'max width stacked',
    () => <EntityHeader {...props} maxWidth={maxWidths.token} />,
    {viewport: 480, tags: {layout: 'stacked', area: 'core'}}
  );

  it.snapshot('loading', () => <EntityHeader {...props} isLoading />, {
    viewport: 900,
    tags: {state: 'loading', area: 'core'},
  });

  it.snapshot('title only', () => <EntityHeader title={props.title} />, {
    viewport: 900,
    tags: {slots: 'title', area: 'core'},
  });

  it.snapshot(
    'linked and plain stats',
    () => (
      <MemoryRouter>
        <EntityHeader
          title={props.title}
          stats={{
            label: 'Replay stats',
            items: [
              {label: {type: 'link', content: 'Errors', to: '/replays/1/'}, value: 3},
              {label: 'Errors', value: {type: 'link', content: 3, to: '/replays/1/'}},
              {
                label: {type: 'link', content: 'Errors', to: '/replays/1/'},
                value: {type: 'link', content: 3, to: '/issues/'},
              },
              {
                label: {
                  type: 'link',
                  content: 'Errors',
                  to: '/replays/1/',
                  tooltip: 'Why',
                },
                value: {type: 'link', content: 3, to: '/issues/', tooltip: 'Split'},
              },
              {label: 'Errors', value: 3},
            ],
          }}
        />
      </MemoryRouter>
    ),
    {viewport: 900, tags: {area: 'core'}}
  );

  // An empty value keeps the value's typography, so it should sit on the same
  // baseline and row height as the populated stats beside it.
  it.snapshot(
    'empty stats',
    () => (
      <MemoryRouter>
        <EntityHeader
          title={props.title}
          stats={{
            label: 'Build stats',
            items: [
              {label: 'Install Size', value: '12 MB'},
              {label: 'Cost', value: null},
              {label: {type: 'link', content: 'Errors', to: '/replays/1/'}, value: null},
              {label: 'Issues', value: {type: 'link', content: null, to: '/issues/'}},
              {
                label: 'Download Size',
                value: {
                  type: 'text',
                  content: null,
                  tooltip: 'Not reported for this platform',
                },
              },
            ],
          }}
        />
      </MemoryRouter>
    ),
    {viewport: 900, tags: {state: 'empty', area: 'core'}}
  );

  describe.each([480, 900])('late metadata at %s', viewport => {
    it.snapshot.each([true, false])(
      'loading %s',
      isLoading => (
        <EntityHeader
          title={props.title}
          isLoading={isLoading}
          metadata={{
            label: 'Replay properties',
            items: [
              isLoading ? null : {label: 'Started at', type: 'text', value: '2h ago'},
              isLoading ? null : {label: 'Browser', type: 'text', value: 'Chrome'},
            ],
          }}
          stats={{label: 'Replay stats', items: [{label: 'Errors', value: 0}]}}
        />
      ),
      isLoading => ({
        viewport,
        tags: {state: isLoading ? 'loading' : 'loaded', area: 'core'},
      })
    );
  });

  // Past `maxVisible` the entries collapse into "+N more"; the rest wrap onto
  // further lines rather than overflow a narrow header, under a label that
  // stays on the first line. The harness renders on the server, where there is
  // no container to measure, so `maxVisible` resolves to its `zero` value at
  // every width.
  it.snapshot.each([480, 900])(
    'metadata list at %s',
    () => <ToolsHeader maxVisible={{zero: 6, md: 8}} />,
    viewport => ({viewport, tags: {area: 'core'}})
  );

  // What "+N more" expands to. The harness cannot click, so a list with no
  // `maxVisible` draws the same entries; beside the collapsed case at the same
  // width, only the added lines may differ.
  it.snapshot('metadata list expanded', () => <ToolsHeader />, {
    viewport: 480,
    tags: {area: 'core'},
  });

  // The list's label comes before the first entry's graphic, so every graphic
  // sits beside its own value.
  it.snapshot.each([240, 480])(
    'metadata list with entry graphics at %s',
    () => (
      <EntityHeader
        title={{type: 'text', label: 'Issue type', value: 'ValueError'}}
        metadata={{
          label: 'Issue properties',
          items: [
            {
              label: 'Browsers',
              type: 'list',
              mode: 'full',
              items: [
                {platform: 'chrome', name: 'Chrome'},
                {platform: 'firefox', name: 'Firefox'},
                {platform: 'safari', name: 'Safari'},
              ].map(({platform, name}) => ({
                key: platform,
                type: 'text',
                value: name,
                leadingGraphic: <PlatformIcon platform={platform} size="16px" />,
              })),
            },
            {label: 'Started at', type: 'text', value: '2h ago'},
          ],
        }}
      />
    ),
    viewport => ({viewport, tags: {area: 'core'}})
  );

  // A value wider than the header truncates, so the pipe after it follows the
  // text that shows rather than landing on top of it.
  it.snapshot(
    'long value',
    () => (
      <EntityHeader
        title={{type: 'text', label: 'Conversation', value: 'Trip planning'}}
        metadata={{
          label: 'Conversation properties',
          items: [
            {
              label: 'Model',
              type: 'text',
              mode: 'full',
              value: 'anthropic/claude-opus-very-long-model-identifier-2026',
            },
            {label: 'Started at', type: 'text', value: '2h ago'},
          ],
        }}
      />
    ),
    {viewport: 240, tags: {area: 'core'}}
  );

  // Long parts of a property share the space and truncate, while short ones
  // such as "id" keep their width, so no part overflows under the pipe.
  it.snapshot(
    'long parts',
    () => (
      <MemoryRouter>
        <EntityHeader
          title={{type: 'text', label: 'Conversation', value: 'Trip planning'}}
          metadata={{
            label: 'Conversation properties',
            items: [
              {
                label: 'Version label',
                mode: 'full',
                type: 'text',
                value: 'value-of-some-length-here',
                secondary: {label: 'build', value: 'secondary-value-long-1234567890'},
              },
              {
                label: 'A very long full mode label here',
                mode: 'full',
                type: 'link',
                to: '/x/',
                value: 'a-linked-value',
              },
              {
                label: 'id',
                mode: 'full',
                type: 'text',
                value: 'a-long-identifier-value-0123456789',
              },
              {label: 'Started at', type: 'text', value: '2h ago'},
            ],
          }}
        />
      </MemoryRouter>
    ),
    {viewport: 240, tags: {area: 'core'}}
  );

  // The harness does not freeze time, so the relative date is anchored to the
  // render rather than fixed: it always reads "5min ago". The provider pins
  // the absolute one's timezone and clock.
  it.snapshot(
    'dates',
    () => (
      <DateTimeProvider value={{timezone: 'America/Los_Angeles', clock: '12'}}>
        <EntityHeader
          title={{type: 'text', label: 'Replay user', value: 'anonymous@example.com'}}
          metadata={{
            label: 'Replay properties',
            items: [
              {
                label: 'Started at',
                type: 'date',
                mode: 'full',
                date: '2025-06-09T04:05:09Z',
              },
              {
                label: 'Last seen',
                type: 'date',
                mode: 'full',
                date: new Date(Date.now() - 5 * 60 * 1000),
                format: 'relative',
              },
            ],
          }}
        />
      </DateTimeProvider>
    ),
    {viewport: 640, tags: {area: 'core'}}
  );
});
