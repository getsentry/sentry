import {EventFixture} from 'sentry-fixture/event';
import {EventStacktraceFrameFixture} from 'sentry-fixture/eventStacktraceFrame';
import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen} from 'sentry-test/reactTestingLibrary';

import {ConfigStore} from 'sentry/stores/configStore';
import type {StacktraceType} from 'sentry/types/stacktrace';
import {StacktraceOrder} from 'sentry/types/user';

import {IssueStackTracePreview} from './issueStackTracePreview';

function makeNativePreview() {
  const stacktrace: StacktraceType = {
    frames: [
      EventStacktraceFrameFixture({
        filename: 'ViewController.m',
        function: 'ViewController.causeCrash',
        inApp: true,
        instructionAddr: '0x100001000',
        package: '/build/CrashyApp.app/CrashyApp',
        platform: 'cocoa',
      }),
    ],
    framesOmitted: null,
    hasSystemFrames: false,
    registers: null,
  };

  return {event: EventFixture({platform: 'cocoa'}), stacktrace};
}

describe('IssueStackTracePreview', () => {
  const user = ConfigStore.get('user');

  beforeEach(() => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/sentry-app-components/',
      body: [],
    });
  });

  afterEach(() => {
    ConfigStore.set('user', user);
  });

  it('renders legacy native stack trace previews without the feature flag', () => {
    const {event, stacktrace} = makeNativePreview();

    render(<IssueStackTracePreview event={event} stacktrace={stacktrace} />);

    expect(screen.getByTestId('stack-trace-frame')).toBeInTheDocument();
    expect(
      screen.queryByTestId('native-stack-trace-frame-title')
    ).not.toBeInTheDocument();
  });

  it('renders new native stack trace previews with the feature flag', () => {
    const {event, stacktrace} = makeNativePreview();

    render(<IssueStackTracePreview event={event} stacktrace={stacktrace} />, {
      organization: OrganizationFixture({features: ['issue-details-native-stack-trace']}),
    });

    expect(screen.getByTestId('native-stack-trace-frame-title')).toBeInTheDocument();
    expect(screen.queryByTestId('stack-trace-frame')).not.toBeInTheDocument();
  });

  it('expands the most recent in-app frame in a shortened native preview', () => {
    const {event, stacktrace} = makeNativePreview();
    stacktrace.frames = ['caller', 'callee'].map(name =>
      EventStacktraceFrameFixture({function: name, inApp: true, platform: 'cocoa'})
    );

    render(
      <IssueStackTracePreview
        event={event}
        stacktrace={stacktrace}
        maxDepth={1}
        collapseAll={false}
      />,
      {
        organization: OrganizationFixture({
          features: ['issue-details-native-stack-trace'],
        }),
      }
    );

    expect(screen.getByText('callee')).toBeVisible();
    expect(screen.getByRole('button', {name: 'Collapse frame details'})).toBeVisible();
    expect(screen.queryByText('caller')).not.toBeInTheDocument();
  });

  it.each(['python', 'cocoa'] as const)(
    'shows every system-only %s frame in the preferred order',
    platform => {
      ConfigStore.set('user', {
        ...user,
        options: {...user.options, stacktraceOrder: StacktraceOrder.MOST_RECENT_LAST},
      });
      const event = EventFixture({platform});
      const stacktrace: StacktraceType = {
        frames: ['system_start', 'system_wait', 'system_end'].map(name =>
          EventStacktraceFrameFixture({function: name, inApp: false, platform})
        ),
        framesOmitted: null,
        hasSystemFrames: true,
        registers: null,
      };

      render(<IssueStackTracePreview event={event} stacktrace={stacktrace} />, {
        organization: OrganizationFixture({
          features: ['issue-details-native-stack-trace'],
        }),
      });

      const middle = screen.getByText('system_wait');
      expect(screen.getByText('system_start')).toAppearBefore(middle);
      expect(middle).toAppearBefore(screen.getByText('system_end'));
    }
  );
});
