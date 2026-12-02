import {EventFixture} from 'sentry-fixture/event';
import {FrameFixture} from 'sentry-fixture/frame';
import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import type {Event} from 'sentry/types/event';
import {EntryType} from 'sentry/types/event';

import {
  MetricKitHangFlamegraphBanner,
  shouldShowMetricKitHangFlamegraphBanner,
} from './metricKitHangFlamegraphBanner';

function makeHangEvent({
  sdkName = 'sentry.cocoa',
  mechanism = 'mx_hang_diagnostic',
}: {mechanism?: string; sdkName?: string} = {}): Event {
  return EventFixture({
    sdk: {name: sdkName, version: '9.35.0'},
    tags: [{key: 'mechanism', value: mechanism}],
    entries: [
      {
        type: EntryType.EXCEPTION,
        data: {
          values: [
            {
              type: 'MXHangDiagnostic',
              value: 'MXHangDiagnostic hangDuration:2.5 s',
              stacktrace: {
                frames: [
                  FrameFixture({function: 'main', parentIndex: -1, sampleCount: 10}),
                  FrameFixture({function: 'doWork', parentIndex: 0, sampleCount: 5}),
                ],
              },
            },
          ],
        },
      },
    ],
  });
}

describe('shouldShowMetricKitHangFlamegraphBanner', () => {
  const organization = OrganizationFixture({
    features: ['event-attachments', 'flamegraph-attachments'],
  });

  it('shows for legacy MetricKit hang events from sentry-cocoa', () => {
    expect(shouldShowMetricKitHangFlamegraphBanner(makeHangEvent(), organization)).toBe(
      true
    );
  });

  it('hides when the stack trace is not a flattened call tree', () => {
    expect(
      shouldShowMetricKitHangFlamegraphBanner(
        EventFixture({
          sdk: {name: 'sentry.cocoa', version: '9.35.0'},
          tags: [{key: 'mechanism', value: 'mx_hang_diagnostic'}],
          entries: [],
        }),
        organization
      )
    ).toBe(false);
  });

  it('hides for other mechanisms and SDKs', () => {
    expect(
      shouldShowMetricKitHangFlamegraphBanner(
        makeHangEvent({mechanism: 'AppHang'}),
        organization
      )
    ).toBe(false);
    expect(
      shouldShowMetricKitHangFlamegraphBanner(
        makeHangEvent({sdkName: 'sentry.cocoa.react-native'}),
        organization
      )
    ).toBe(false);
  });

  it('hides when the organization cannot see flame graph attachments', () => {
    expect(
      shouldShowMetricKitHangFlamegraphBanner(
        makeHangEvent(),
        OrganizationFixture({features: ['event-attachments']})
      )
    ).toBe(false);
  });
});

describe('MetricKitHangFlamegraphBanner', () => {
  beforeEach(() => {
    MockApiClient.clearMockResponses();
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/prompts-activity/',
      body: {data: {}},
    });
  });

  it('shows the banner and can be dismissed', async () => {
    const dismissMock = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/prompts-activity/',
      method: 'PUT',
    });

    render(<MetricKitHangFlamegraphBanner projectId="123" />);

    expect(
      await screen.findByText('Send MetricKit Hangs as Flame Graphs')
    ).toBeInTheDocument();

    await userEvent.click(screen.getByTestId('icon-close'));
    await userEvent.click(screen.getByRole('menuitemradio', {name: 'Dismiss'}));

    expect(dismissMock).toHaveBeenCalledWith(
      '/organizations/org-slug/prompts-activity/',
      expect.objectContaining({
        data: expect.objectContaining({
          feature: 'issue_metrickit_hang_flamegraph_onboarding',
          status: 'dismissed',
        }),
      })
    );
    expect(
      screen.queryByText('Send MetricKit Hangs as Flame Graphs')
    ).not.toBeInTheDocument();
  });
});
