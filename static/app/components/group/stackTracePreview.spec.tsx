import {EventFixture} from 'sentry-fixture/event';
import {EventStacktraceFrameFixture} from 'sentry-fixture/eventStacktraceFrame';
import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen} from 'sentry-test/reactTestingLibrary';

import type {StacktraceType} from 'sentry/types/stacktrace';

import {StackTracePreviewContent} from './stackTracePreview';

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

describe('StackTracePreviewContent', () => {
  beforeEach(() => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/sentry-app-components/',
      body: [],
    });
  });

  it('renders legacy native stack trace previews without the feature flag', () => {
    const {event, stacktrace} = makeNativePreview();

    render(<StackTracePreviewContent event={event} stacktrace={stacktrace} />);

    expect(screen.getByTestId('stack-trace-frame')).toBeInTheDocument();
    expect(
      screen.queryByTestId('native-stack-trace-frame-title')
    ).not.toBeInTheDocument();
  });

  it('renders new native stack trace previews with the feature flag', () => {
    const {event, stacktrace} = makeNativePreview();

    render(<StackTracePreviewContent event={event} stacktrace={stacktrace} />, {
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
      <StackTracePreviewContent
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

  it('shows every system-only native frame in the new preview', () => {
    const {event, stacktrace} = makeNativePreview();
    stacktrace.frames = ['system_start', 'system_wait', 'system_end'].map(functionName =>
      EventStacktraceFrameFixture({
        function: functionName,
        inApp: false,
        platform: 'cocoa',
      })
    );

    render(<StackTracePreviewContent event={event} stacktrace={stacktrace} />, {
      organization: OrganizationFixture({features: ['issue-details-native-stack-trace']}),
    });

    expect(screen.getByText('system_start')).toBeInTheDocument();
    expect(screen.getByText('system_wait')).toBeInTheDocument();
    expect(screen.getByText('system_end')).toBeInTheDocument();
  });
});
