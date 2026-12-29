import {Fragment} from 'react';
import type {Location} from 'history';
import {LocationFixture} from 'sentry-fixture/locationFixture';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {ReleaseFixture} from 'sentry-fixture/release';
import {ThemeFixture} from 'sentry-fixture/theme';
import {UserFixture} from 'sentry-fixture/user';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {DateTimeProvider} from '@sentry/scraps/dateTime';

import {getDefaultPageFilterSelection} from 'sentry/components/pageFilters/constants';
import {ConfigStore} from 'sentry/stores/configStore';
import * as qs from 'sentry/utils/url/qs';
import type {AttributesFieldRendererProps} from 'sentry/views/explore/components/traceItemAttributes/attributesTree';

import type {RendererExtra} from './fieldRenderers';
import {LogAttributesRendererMap} from './fieldRenderers';
import {OurLogKnownFieldKey, type LogRowItem} from './types';

const TimestampRenderer = LogAttributesRendererMap[OurLogKnownFieldKey.TIMESTAMP];
const TraceIDRenderer = LogAttributesRendererMap[OurLogKnownFieldKey.TRACE_ID];
const SpanIDRenderer = LogAttributesRendererMap[OurLogKnownFieldKey.SPAN_ID];

type LogFieldRendererProps = AttributesFieldRendererProps<RendererExtra>;

describe('Logs Field Renderers', () => {
  const organization = OrganizationFixture();

  const makeRendererProps = (
    timestamp: string,
    attributes: Record<string, string | number> = {},
    shouldRenderHoverElements = false
  ): LogFieldRendererProps => ({
    item: {
      fieldKey: OurLogKnownFieldKey.TIMESTAMP,
      value: timestamp,
      metaFieldType: 'date',
      unit: null,
    } as LogRowItem,
    meta: {fields: {[OurLogKnownFieldKey.TIMESTAMP]: 'date'}, units: {}},
    extra: {
      organization,
      location: LocationFixture(),
      navigate: jest.fn(),
      theme: ThemeFixture(),
      attributeTypes: {},
      attributes,
      caseSensitiveHighlighting: false,
      datetime: getDefaultPageFilterSelection().datetime,
      highlightTerms: [],
      logColors: {text: '#000', background: '#fff'} as any,
      projectSlug: 'test-project',
      shouldRenderHoverElements,
    },
    basicRendered: <span>{timestamp}</span>,
  });

  beforeEach(() => {
    ConfigStore.set('user', UserFixture());
  });

  describe('TimestampRenderer', () => {
    const timestamp = '2024-01-15T14:30:45.123Z';

    it('renders timestamp in 12h format by default', () => {
      expect(TimestampRenderer).toBeDefined();
      const props = makeRendererProps(timestamp);
      const result = TimestampRenderer!(props);

      render(
        <DateTimeProvider value={{timezone: 'UTC', clock: '12'}}>
          <Fragment>{result}</Fragment>
        </DateTimeProvider>
      );
      expect(screen.getByText(/Jan 15, 2024 2:30:45\.123 PM/)).toBeInTheDocument();
    });

    it('renders timestamp in 24h format when user preference is set', () => {
      expect(TimestampRenderer).toBeDefined();

      const props = makeRendererProps(timestamp);
      const result = TimestampRenderer!(props);

      render(
        <DateTimeProvider value={{timezone: 'UTC', clock: '24'}}>
          <Fragment>{result}</Fragment>
        </DateTimeProvider>
      );
      expect(screen.getByText(/Jan 15, 2024 14:30:45\.123/)).toBeInTheDocument();
      expect(screen.queryByText(/AM|PM/)).not.toBeInTheDocument();
    });

    it('renders milliseconds when present', () => {
      expect(TimestampRenderer).toBeDefined();
      const props = makeRendererProps(timestamp);
      const result = TimestampRenderer!(props);

      render(
        <DateTimeProvider value={{timezone: 'UTC', clock: '12'}}>
          <Fragment>{result}</Fragment>
        </DateTimeProvider>
      );
      expect(screen.getByText(/\.123/)).toBeInTheDocument();
    });

    it('uses precise timestamp when available', () => {
      expect(TimestampRenderer).toBeDefined();
      const preciseTimestamp = '1705329045123456789';
      const props = makeRendererProps(timestamp, {
        [OurLogKnownFieldKey.TIMESTAMP_PRECISE]: preciseTimestamp,
      });
      const result = TimestampRenderer!(props);

      render(
        <DateTimeProvider value={{timezone: 'UTC', clock: '12'}}>
          <Fragment>{result}</Fragment>
        </DateTimeProvider>
      );
      expect(screen.getByText(/2:30:45\.123/)).toBeInTheDocument();
    });

    it('renders in different timezone', () => {
      expect(TimestampRenderer).toBeDefined();
      const user = UserFixture();
      user.options.timezone = 'Europe/London';
      ConfigStore.set('user', user);

      const props = makeRendererProps(timestamp);
      const result = TimestampRenderer!(props);

      render(
        <DateTimeProvider value={{timezone: 'UTC', clock: '12'}}>
          <Fragment>{result}</Fragment>
        </DateTimeProvider>
      );
      expect(screen.getByText(/Jan 15, 2024 2:30:45\.123 PM/)).toBeInTheDocument();
    });

    it('renders in 24h format with different timezone', () => {
      expect(TimestampRenderer).toBeDefined();

      const props = makeRendererProps(timestamp);
      const result = TimestampRenderer!(props);

      render(
        <DateTimeProvider value={{timezone: 'Asia/Tokyo', clock: '24'}}>
          <Fragment>{result}</Fragment>
        </DateTimeProvider>
      );
      expect(screen.getByText(/Jan 15, 2024 23:30:45\.123/)).toBeInTheDocument();
      expect(screen.queryByText(/AM|PM/)).not.toBeInTheDocument();
    });

    it('renders tooltip on hover', async () => {
      expect(TimestampRenderer).toBeDefined();
      const props = makeRendererProps(timestamp, {}, true);
      const result = TimestampRenderer!(props);

      render(
        <DateTimeProvider value={{timezone: 'UTC', clock: '12'}}>
          <Fragment>{result}</Fragment>
        </DateTimeProvider>
      );

      const timestampElement = screen.getByText(/Jan 15, 2024 2:30:45\.123 PM/);
      expect(timestampElement).toBeInTheDocument();

      await userEvent.hover(timestampElement);

      await waitFor(() => {
        expect(screen.getByText(/Jan 15, 2024.*2:30:45\.123 PM UTC/)).toBeInTheDocument();
      });
    });
  });

  describe('TraceIDRenderer', () => {
    const timestamp = '2024-01-15T14:30:45.123Z';
    const traceId = 'a'.repeat(32);

    const renderTraceLink = ({
      datetime,
      locationQuery = {},
      logTimestamp,
    }: {
      datetime: RendererExtra['datetime'];
      locationQuery?: Location['query'];
      logTimestamp?: string;
    }) => {
      const props = makeRendererProps(
        timestamp,
        logTimestamp ? {[OurLogKnownFieldKey.TIMESTAMP]: logTimestamp} : {}
      );
      const result = TraceIDRenderer!({
        ...props,
        item: {
          fieldKey: OurLogKnownFieldKey.TRACE_ID,
          value: traceId,
          metaFieldType: 'string',
          unit: null,
        } as LogRowItem,
        extra: {
          ...props.extra,
          datetime,
          location: LocationFixture({query: locationQuery}),
        },
        basicRendered: <span>{traceId}</span>,
      });

      render(<Fragment>{result}</Fragment>);

      const link = screen.getByRole('link', {name: traceId});

      return qs.parse(link.getAttribute('href')!.split('?')[1]!);
    };

    it('drops the date range when the log has a timestamp', () => {
      const query = renderTraceLink({
        datetime: {period: '10m', start: null, end: null, utc: null},
        locationQuery: {
          statsPeriod: '10m',
          start: '2024-01-15T14:20:00.000',
          end: '2024-01-15T14:40:00.000',
          utc: 'true',
        },
        logTimestamp: timestamp,
      });

      expect(query).toEqual({source: 'logs', timestamp: '1705329045.123'});
    });

    it('keeps the relative period when the log has no timestamp', () => {
      const query = renderTraceLink({
        datetime: {period: '7d', start: null, end: null, utc: null},
      });

      expect(query).toEqual(expect.objectContaining({statsPeriod: '7d'}));
    });

    it('keeps the absolute range when the log has no timestamp', () => {
      const query = renderTraceLink({
        datetime: {
          period: null,
          start: '2024-01-14T00:00:00.000',
          end: '2024-01-16T00:00:00.000',
          utc: true,
        },
      });

      expect(query).toEqual(
        expect.objectContaining({
          pageStart: '2024-01-14T00:00:00.000',
          pageEnd: '2024-01-16T00:00:00.000',
        })
      );
      expect(query).not.toHaveProperty('statsPeriod');
    });
  });

  describe('SpanIDRenderer', () => {
    const logTimestamp = '2024-01-15T14:30:45.123Z';
    const traceId = 'a'.repeat(32);
    const spanId = 'b'.repeat(16);

    const renderSpanLink = (attributes: Record<string, string>) => {
      const props = makeRendererProps(logTimestamp, attributes);
      return SpanIDRenderer!({
        ...props,
        item: {
          fieldKey: OurLogKnownFieldKey.SPAN_ID,
          value: spanId,
          metaFieldType: 'string',
          unit: null,
        } as LogRowItem,
        basicRendered: <span>{spanId}</span>,
      });
    };

    it('links to the waterfall with the span node open', () => {
      render(
        <Fragment>
          {renderSpanLink({
            [OurLogKnownFieldKey.TRACE_ID]: traceId,
            [OurLogKnownFieldKey.TIMESTAMP]: logTimestamp,
          })}
        </Fragment>
      );

      const href = screen.getByRole('link', {name: spanId}).getAttribute('href')!;
      const [pathname, search] = href.split('?');

      expect(pathname).toBe(
        `/organizations/${organization.slug}/explore/logs/trace/${traceId}/`
      );
      expect(qs.parse(search!)).toEqual({
        node: `span-${spanId}`,
        source: 'logs',
        tab: 'waterfall',
        timestamp: '1705329045.123',
      });
    });

    it('falls back to plain text when the log has no trace', () => {
      render(<Fragment>{renderSpanLink({})}</Fragment>);

      expect(screen.queryByRole('link')).not.toBeInTheDocument();
      expect(screen.getByText(spanId)).toBeInTheDocument();
    });

    it('cannot open the span node without a timestamp attribute', () => {
      render(
        <Fragment>{renderSpanLink({[OurLogKnownFieldKey.TRACE_ID]: traceId})}</Fragment>
      );

      const href = screen.getByRole('link', {name: spanId}).getAttribute('href')!;

      expect(qs.parse(href.split('?')[1]!)).not.toHaveProperty('node');
    });
  });

  describe('code path renderer', () => {
    it('loads the source link on hover when called as a plain function', async () => {
      const filePath = 'src/checkout/cart.py';
      const releaseVersion = 'shop@1.4.0';
      MockApiClient.addMockResponse({
        url: `/projects/${organization.slug}/test-project/releases/${encodeURIComponent(releaseVersion)}/`,
        body: ReleaseFixture({version: releaseVersion}),
      });
      MockApiClient.addMockResponse({
        url: `/projects/${organization.slug}/test-project/stacktrace-link/`,
        body: {sourceUrl: 'https://github.com/example/shop/cart.py', integrations: []},
      });

      // Calling the renderer outside of a render keeps its result fixed, like a
      // caller memoized by the React Compiler does.
      const rendered = LogAttributesRendererMap[OurLogKnownFieldKey.CODE_FILE_PATH]!({
        ...makeRendererProps('2024-01-15T14:30:45.123Z', {
          [OurLogKnownFieldKey.RELEASE]: releaseVersion,
        }),
        item: {
          fieldKey: OurLogKnownFieldKey.CODE_FILE_PATH,
          value: filePath,
          metaFieldType: 'string',
          unit: null,
        } as LogRowItem,
        basicRendered: <span>{filePath}</span>,
      });
      render(<Fragment>{rendered}</Fragment>);

      await userEvent.hover(screen.getByText(filePath));

      expect(await screen.findByRole('link', {name: filePath})).toHaveAttribute(
        'href',
        'https://github.com/example/shop/cart.py'
      );
    });
  });
});
