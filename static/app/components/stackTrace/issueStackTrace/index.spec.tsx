import {EventFixture} from 'sentry-fixture/event';
import {EventEntryStacktraceFixture} from 'sentry-fixture/eventEntryStacktrace';
import {ExceptionValueFixture} from 'sentry-fixture/exceptionValue';
import {FrameFixture} from 'sentry-fixture/frame';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {DetailedProjectFixture} from 'sentry-fixture/project';

import {
  render,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';

import {IssueStackTrace} from 'sentry/components/stackTrace/issueStackTrace';
import {ConfigStore} from 'sentry/stores/configStore';
import {ProjectsStore} from 'sentry/stores/projectsStore';
import type {StacktraceType} from 'sentry/types/stacktrace';
import {StacktraceOrder} from 'sentry/types/user';

type StacktraceWithFrames = StacktraceType & {
  frames: NonNullable<StacktraceType['frames']>;
};

const DISPLAY_OPTIONS_STORAGE_KEY =
  'issue-details-stracktrace-display-org-slug-project-slug';

function makeStackTraceData(): {
  event: ReturnType<typeof EventFixture>;
  stacktrace: StacktraceWithFrames;
} {
  const entry = EventEntryStacktraceFixture();

  return {
    event: EventFixture({platform: 'python', projectID: '1', entries: [entry]}),
    stacktrace: {
      ...entry.data,
      hasSystemFrames: true,
      frames:
        entry.data.frames?.map((frame, index) => ({...frame, inApp: index >= 2})) ?? [],
    },
  };
}

/** Minimal stacktrace with a single frame (no context lines) for copy-text tests. */
function makeCopyTestData() {
  const stacktrace: StacktraceWithFrames = {
    hasSystemFrames: false,
    framesOmitted: null,
    registers: null,
    frames: [
      FrameFixture({
        filename: 'app/main.py',
        function: 'handle',
        lineNo: 42,
        platform: undefined,
        context: [],
      }),
    ],
  };
  const event = EventFixture({
    platform: 'python',
    projectID: '1',
    entries: [{type: 'exception' as const, data: {values: []}}],
  });
  return {event, stacktrace};
}

describe('IssueStackTrace', () => {
  beforeEach(() => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/sentry-app-components/',
      body: [],
    });
    localStorage.clear();
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/prompts-activity/',
      body: {dismissed_ts: undefined, snoozed_ts: undefined},
    });
    MockApiClient.addMockResponse({
      url: '/projects/org-slug/project-slug/stacktrace-link/',
      body: {config: null, sourceUrl: null, integrations: []},
    });
    MockApiClient.addMockResponse({
      url: '/projects/org-slug/project-slug/',
      body: DetailedProjectFixture({id: '1', slug: 'project-slug'}),
    });
    Object.assign(navigator, {
      clipboard: {writeText: jest.fn().mockResolvedValue(undefined)},
    });
  });

  it('loads the Apple crash report for a native exception without threads', async () => {
    const {stacktrace} = makeCopyTestData();
    stacktrace.frames = [
      FrameFixture({
        platform: 'cocoa',
        function: 'causeCrash',
        rawFunction: null,
        module: null,
      }),
    ];
    const exception = {
      type: 'EXC_BAD_ACCESS',
      value: 'invalid address',
      module: null,
      mechanism: null,
      threadId: null,
      rawStacktrace: null,
      stacktrace,
    };
    const event = EventFixture({
      platform: 'cocoa',
      entries: [{type: 'exception', data: {values: [exception]}}],
    });
    const report = MockApiClient.addMockResponse({
      url: `/projects/org-slug/project-slug/events/${event.id}/apple-crash-report`,
      match: [MockApiClient.matchQuery({minified: 'false'})],
      body: 'Thread 0 Crashed: causeCrash',
    });

    render(
      <IssueStackTrace event={event} values={[exception]} projectSlug="project-slug" />
    );

    expect(await screen.findByText('causeCrash')).toBeInTheDocument();
    expect(screen.getByRole('heading', {name: 'EXC_BAD_ACCESS'})).toBeInTheDocument();
    expect(report).not.toHaveBeenCalled();

    await userEvent.click(screen.getByRole('button', {name: 'Display options'}));
    await userEvent.click(screen.getByRole('option', {name: 'Raw Stack Trace'}));
    await userEvent.keyboard('{Escape}');

    expect(await screen.findByText('Thread 0 Crashed: causeCrash')).toBeInTheDocument();
    expect(report).toHaveBeenCalledTimes(1);
    expect(screen.getByRole('button', {name: 'Download'})).toHaveAttribute(
      'href',
      `/api/0/projects/org-slug/project-slug/events/${event.id}/apple-crash-report?minified=false&download=1`
    );
  });

  it.each(['cocoa', 'c'] as const)(
    'formats standalone %s raw traces without requesting an Apple report',
    async platform => {
      const {stacktrace} = makeCopyTestData();
      stacktrace.frames = [
        FrameFixture({platform, function: 'logMessage', rawFunction: null, module: null}),
      ];
      const event = EventFixture({
        platform,
        entries: [{type: 'stacktrace', data: stacktrace}],
      });
      const report = MockApiClient.addMockResponse({
        url: `/projects/org-slug/project-slug/events/${event.id}/apple-crash-report`,
        body: 'Unexpected Apple report',
      });
      render(
        <IssueStackTrace
          event={event}
          stacktrace={stacktrace}
          projectSlug="project-slug"
        />
      );

      expect(
        await screen.findByTestId('native-stack-trace-frame-title')
      ).toHaveTextContent('logMessage');
      await userEvent.click(screen.getByRole('button', {name: 'Display options'}));
      expect(
        screen.getByRole('option', {name: 'Absolute Addresses'})
      ).toBeInTheDocument();
      await userEvent.click(screen.getByRole('option', {name: 'Raw Stack Trace'}));
      await userEvent.keyboard('{Escape}');
      expect(screen.getByText(/logMessage/, {selector: 'pre'})).toBeInTheDocument();
      expect(report).not.toHaveBeenCalled();
    }
  );

  it('renders native frames in a non-native event as native rows', async () => {
    const {stacktrace} = makeCopyTestData();
    stacktrace.frames = [FrameFixture({platform: 'cocoa', function: 'nativeCrash'})];
    const exception = ExceptionValueFixture({stacktrace});
    const event = EventFixture({platform: 'javascript'});

    render(<IssueStackTrace event={event} values={[exception]} />);

    expect(await screen.findByTestId('native-stack-trace-frame-title')).toHaveTextContent(
      'nativeCrash'
    );
  });

  it('does not render when event has threads', () => {
    const {event, stacktrace} = makeStackTraceData();
    const eventWithThreads = EventFixture({
      ...event,
      entries: [
        ...event.entries,
        {type: 'threads' as const, data: {values: [{id: 0, current: true}]}},
      ],
    });

    const {container} = render(
      <IssueStackTrace
        event={eventWithThreads}
        values={[
          {
            type: 'ValueError',
            value: 'list index out of range',
            module: 'raven.base',
            mechanism: {handled: false, type: 'generic'},
            stacktrace,
            threadId: null,
            rawStacktrace: null,
          },
        ]}
      />
    );

    expect(container).toBeEmptyDOMElement();
  });

  it('renders exception details when no structured stacktrace is available', async () => {
    const event = EventFixture({
      platform: 'python',
      projectID: '1',
      entries: [{type: 'exception' as const, data: {values: []}}],
    });

    render(
      <IssueStackTrace
        event={event}
        values={[
          {
            type: 'ValueError',
            value: 'bad value',
            module: null,
            mechanism: null,
            stacktrace: null,
            rawStacktrace: null,
            threadId: null,
          },
        ]}
      />
    );

    expect(await screen.findByText('Stack Trace')).toBeInTheDocument();
    expect(screen.getByText('ValueError')).toBeInTheDocument();
    expect(screen.getByText('bad value')).toBeInTheDocument();
    expect(screen.getByText('No stack trace available')).toBeInTheDocument();
  });

  it('persists raw and minified display selections per project', async () => {
    const {event, stacktrace} = makeStackTraceData();
    const minifiedStacktrace = {
      ...stacktrace,
      frames: stacktrace.frames.map((frame, index) => ({
        ...frame,
        filename: `minified/${index}.js`,
        function: frame.rawFunction ?? `raw_fn_${index}`,
      })),
    };

    const {unmount} = render(
      <IssueStackTrace
        event={event}
        projectSlug="project-slug"
        values={[
          {
            type: 'ValueError',
            value: 'list index out of range',
            module: 'raven.base',
            mechanism: {handled: false, type: 'generic'},
            stacktrace,
            threadId: null,
            rawStacktrace: minifiedStacktrace,
          },
        ]}
      />
    );

    await userEvent.click(await screen.findByRole('button', {name: 'Display options'}));
    await userEvent.click(await screen.findByRole('option', {name: 'Raw Stack Trace'}));
    await userEvent.click(await screen.findByRole('option', {name: 'Unsymbolicated'}));
    await userEvent.keyboard('{Escape}');

    await waitFor(() => {
      const stored = JSON.parse(localStorage.getItem(DISPLAY_OPTIONS_STORAGE_KEY)!);
      expect(stored).toEqual(expect.arrayContaining(['raw-stack-trace', 'minified']));
    });

    unmount();

    render(
      <IssueStackTrace
        event={event}
        projectSlug="project-slug"
        values={[
          {
            type: 'ValueError',
            value: 'list index out of range',
            module: 'raven.base',
            mechanism: {handled: false, type: 'generic'},
            stacktrace,
            threadId: null,
            rawStacktrace: minifiedStacktrace,
          },
        ]}
      />
    );

    expect(await screen.findByText(/File "minified\/\d+\.js"/)).toBeInTheDocument();
  });

  it('preserves minified preference when current event has no raw stacktrace', async () => {
    const {event, stacktrace} = makeStackTraceData();
    localStorage.setItem(DISPLAY_OPTIONS_STORAGE_KEY, JSON.stringify(['minified']));

    render(
      <IssueStackTrace
        event={event}
        projectSlug="project-slug"
        values={[
          {
            type: 'ValueError',
            value: 'list index out of range',
            module: 'raven.base',
            mechanism: {handled: false, type: 'generic'},
            stacktrace,
            threadId: null,
            rawStacktrace: null,
          },
        ]}
      />
    );

    await waitFor(() => {
      expect(JSON.parse(localStorage.getItem(DISPLAY_OPTIONS_STORAGE_KEY)!)).toEqual([
        'minified',
      ]);
    });
  });

  describe.each([
    {view: 'issue details', isShared: false},
    {view: 'shared issue', isShared: true},
  ])('$view', ({isShared}) => {
    it.each(['missing', 'empty'])(
      'opens the first available stack trace when the outer trace is %s',
      async outerTrace => {
        const {event, stacktrace} = makeStackTraceData();
        const innerException = ExceptionValueFixture({
          type: 'InnerError',
          value: 'inner failure',
          stacktrace: {
            ...stacktrace,
            frames: [
              FrameFixture({
                filename: 'app/main.py',
                inApp: true,
                lineNo: 42,
                context: [
                  [41, 'before_failure'],
                  [42, 'raise ValueError()'],
                ],
                vars: null,
              }),
            ],
          },
        });
        const values = [
          {...innerException, type: 'OlderError'},
          innerException,
          {
            ...innerException,
            type: 'OuterError',
            value: 'outer failure',
            stacktrace: outerTrace === 'missing' ? null : {...stacktrace, frames: []},
          },
        ];

        render(<IssueStackTrace event={event} values={values} isShared={isShared} />);

        expect(await screen.findByRole('button', {name: 'OuterError'})).toHaveAttribute(
          'aria-expanded',
          'true'
        );
        expect(screen.getByRole('button', {name: 'InnerError'})).toHaveAttribute(
          'aria-expanded',
          'true'
        );
        expect(screen.getByRole('button', {name: 'OlderError'})).toHaveAttribute(
          'aria-expanded',
          'false'
        );
        expect(
          await within(screen.getByRole('group', {name: 'InnerError'})).findByText(
            'before_failure'
          )
        ).toBeVisible();
      }
    );
  });

  it('shares display options across chained issue exceptions', async () => {
    const {event, stacktrace} = makeStackTraceData();
    render(
      <IssueStackTrace
        event={event}
        values={[
          {
            type: 'RootError',
            value: 'root cause',
            module: 'raven.base',
            mechanism: {handled: false, type: 'generic'},
            stacktrace,
            threadId: null,
            rawStacktrace: null,
          },
          {
            type: 'NestedError',
            value: 'nested cause',
            module: 'raven.scripts.runner',
            mechanism: {handled: false, type: 'generic'},
            stacktrace,
            threadId: null,
            rawStacktrace: null,
          },
        ]}
      />
    );

    expect(await screen.findAllByTestId('core-stacktrace-frame-row')).toHaveLength(8);

    await userEvent.click(screen.getByRole('button', {name: 'Display options'}));
    await userEvent.click(await screen.findByRole('option', {name: 'Full Stack Trace'}));

    expect(await screen.findAllByTestId('core-stacktrace-frame-row')).toHaveLength(10);
  });

  it.each([
    [StacktraceOrder.MOST_RECENT_LAST, ['RootError', 'LeafError']],
    [StacktraceOrder.MOST_RECENT_FIRST, ['LeafError', 'RootError']],
  ])('respects the user stack trace order %s on initial render', (order, expected) => {
    const user = ConfigStore.get('user');
    ConfigStore.set('user', {
      ...user,
      options: {...user.options, stacktraceOrder: order},
    });
    try {
      const {event, stacktrace} = makeCopyTestData();
      render(
        <IssueStackTrace
          event={event}
          values={['RootError', 'LeafError'].map(type =>
            ExceptionValueFixture({type, stacktrace})
          )}
        />
      );

      const headings = screen.getAllByRole('heading', {level: 5});
      expected.forEach((type, index) => {
        expect(headings[index]).toHaveTextContent(type);
      });
    } finally {
      ConfigStore.set('user', user);
    }
  });

  it('renders chained exceptions in newest-first order by default and reverses on sort toggle', async () => {
    const {event, stacktrace} = makeStackTraceData();
    render(
      <IssueStackTrace
        event={event}
        values={[
          {
            type: 'RootError',
            value: 'root cause',
            module: 'raven.base',
            mechanism: {handled: false, type: 'generic'},
            stacktrace,
            threadId: null,
            rawStacktrace: null,
          },
          {
            type: 'MiddleError',
            value: 'middle cause',
            module: 'raven.scripts.runner',
            mechanism: {handled: false, type: 'generic'},
            stacktrace,
            threadId: null,
            rawStacktrace: null,
          },
          {
            type: 'LeafError',
            value: 'leaf cause',
            module: 'raven.scripts.runner',
            mechanism: {handled: false, type: 'generic'},
            stacktrace,
            threadId: null,
            rawStacktrace: null,
          },
        ]}
      />
    );

    const headings = screen.getAllByRole('heading', {level: 5});
    expect(headings[0]).toHaveTextContent('LeafError');
    expect(headings[1]).toHaveTextContent('MiddleError');
    expect(headings[2]).toHaveTextContent('RootError');

    await userEvent.click(screen.getByRole('button', {name: 'Display options'}));
    await userEvent.click(await screen.findByRole('option', {name: 'Oldest'}));

    const reorderedHeadings = screen.getAllByRole('heading', {level: 5});
    expect(reorderedHeadings[0]).toHaveTextContent('RootError');
    expect(reorderedHeadings[1]).toHaveTextContent('MiddleError');
    expect(reorderedHeadings[2]).toHaveTextContent('LeafError');
  });

  it('renders annotated text when exception value has PII scrubbing metadata', async () => {
    const {stacktrace} = makeStackTraceData();
    const entryIndex = 0;
    const event = EventFixture({
      platform: 'python',
      projectID: '1',
      entries: [{type: 'exception' as const, data: {values: []}}],
      _meta: {
        entries: {
          [entryIndex]: {
            data: {
              values: {0: {value: {'': {rem: [['project:0', 's', 0, 0]], len: 18}}}},
            },
          },
        },
      },
    });

    render(
      <IssueStackTrace
        event={event}
        values={[
          {
            type: 'ValueError',
            value: null,
            module: null,
            mechanism: null,
            stacktrace,
            rawStacktrace: null,
            threadId: null,
          },
        ]}
      />
    );

    expect(await screen.findByText('<redacted>')).toBeInTheDocument();
  });

  it('shows raw exception type/value/module when minified toggle is active', async () => {
    const {event, stacktrace} = makeStackTraceData();
    const rawStacktrace: StacktraceWithFrames = {
      ...stacktrace,
      frames: stacktrace.frames.map(f => ({
        ...f,
        function: f.function ? `_min_${f.function}` : f.function,
      })),
    };

    render(
      <IssueStackTrace
        event={event}
        values={[
          {
            type: 'ValueError',
            value: 'symbolicated value',
            module: 'app.main',
            mechanism: {handled: false, type: 'generic'},
            stacktrace,
            rawStacktrace,
            rawType: 'RawError',
            rawValue: 'raw value',
            rawModule: 'raw.module',
            threadId: null,
          },
        ]}
      />
    );

    expect(await screen.findByText('ValueError')).toBeInTheDocument();
    expect(screen.getByText('symbolicated value')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Display options'}));
    await userEvent.click(await screen.findByRole('option', {name: 'Unsymbolicated'}));

    expect(await screen.findByText('RawError')).toBeInTheDocument();
    expect(screen.getByText('raw value')).toBeInTheDocument();
  });

  it('falls back to symbolicated values when raw fields are missing', async () => {
    const {event, stacktrace} = makeStackTraceData();
    render(
      <IssueStackTrace
        event={event}
        values={[
          {
            type: 'ValueError',
            value: 'original value',
            module: 'app.main',
            mechanism: {handled: false, type: 'generic'},
            stacktrace,
            rawStacktrace: stacktrace,
            threadId: null,
          },
        ]}
      />
    );

    expect(await screen.findByText('ValueError')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Display options'}));
    await userEvent.click(await screen.findByRole('option', {name: 'Unsymbolicated'}));

    expect(await screen.findByText('ValueError')).toBeInTheDocument();
    expect(screen.getByText('original value')).toBeInTheDocument();
  });

  it('copies raw stacktrace when unsymbolicated toggle is active for chained exceptions', async () => {
    const {event, stacktrace} = makeCopyTestData();
    const rawStacktrace: StacktraceWithFrames = {
      ...stacktrace,
      frames: stacktrace.frames.map(f => ({
        ...f,
        filename: f.filename ? `minified_${f.filename}` : f.filename,
      })),
    };

    render(
      <IssueStackTrace
        event={event}
        values={[
          {
            type: 'RootError',
            value: 'root cause',
            module: 'app.main',
            mechanism: {handled: false, type: 'generic'},
            stacktrace,
            rawStacktrace,
            threadId: null,
          },
          {
            type: 'NestedError',
            value: 'nested cause',
            module: 'app.nested',
            mechanism: {handled: false, type: 'generic'},
            stacktrace,
            rawStacktrace,
            threadId: null,
          },
        ]}
      />
    );

    await userEvent.click(screen.getByRole('button', {name: 'Display options'}));
    await userEvent.click(await screen.findByRole('option', {name: 'Unsymbolicated'}));

    await userEvent.click(screen.getByRole('button', {name: 'Copy as'}));
    await userEvent.click(await screen.findByRole('menuitemradio', {name: 'Text'}));

    const copiedText = jest.mocked(navigator.clipboard.writeText).mock.calls[0]![0];
    expect(copiedText).toMatchInlineSnapshot(`
      "Traceback (most recent call last):
        File "minified_app/main.py", line 42, in handle
      NestedError: nested cause

      Traceback (most recent call last):
        File "minified_app/main.py", line 42, in handle
      RootError: root cause"
    `);
  });

  it('copies stack trace text including exception type and value for a single exception', async () => {
    const {event, stacktrace} = makeCopyTestData();

    render(
      <IssueStackTrace
        event={event}
        values={[
          {
            type: 'ValueError',
            value: 'list index out of range',
            module: null,
            mechanism: {handled: false, type: 'generic'},
            stacktrace,
            rawStacktrace: null,
            threadId: null,
          },
        ]}
      />
    );

    await userEvent.click(screen.getByRole('button', {name: 'Copy as'}));
    await userEvent.click(await screen.findByRole('menuitemradio', {name: 'Text'}));

    const copiedText = jest.mocked(navigator.clipboard.writeText).mock.calls[0]![0];
    expect(copiedText).toMatchInlineSnapshot(`
      "Traceback (most recent call last):
        File "app/main.py", line 42, in handle
      ValueError: list index out of range"
    `);
  });

  it('copies stack trace text without ANSI codes when the exception value contains them', async () => {
    const {event, stacktrace} = makeCopyTestData();

    render(
      <IssueStackTrace
        event={event}
        values={[
          {
            type: 'ValueError',
            value: '\x1B[31mlist index\x1B[0m out of range',
            module: null,
            mechanism: {handled: false, type: 'generic'},
            stacktrace,
            rawStacktrace: null,
            threadId: null,
          },
        ]}
      />
    );

    await userEvent.click(screen.getByRole('button', {name: 'Copy as'}));
    await userEvent.click(await screen.findByRole('menuitemradio', {name: 'Text'}));

    const copiedText = jest.mocked(navigator.clipboard.writeText).mock.calls[0]![0];
    expect(copiedText).toContain('ValueError: list index out of range');
  });

  it('copies stack trace text including exception type and value for chained exceptions', async () => {
    const {event, stacktrace} = makeCopyTestData();

    render(
      <IssueStackTrace
        event={event}
        values={[
          {
            type: 'RootError',
            value: 'root cause',
            module: null,
            mechanism: {handled: false, type: 'generic'},
            stacktrace,
            rawStacktrace: null,
            threadId: null,
          },
          {
            type: 'NestedError',
            value: 'nested cause',
            module: null,
            mechanism: {handled: false, type: 'generic'},
            stacktrace,
            rawStacktrace: null,
            threadId: null,
          },
        ]}
      />
    );

    await userEvent.click(screen.getByRole('button', {name: 'Copy as'}));
    await userEvent.click(await screen.findByRole('menuitemradio', {name: 'Text'}));

    const copiedText = jest.mocked(navigator.clipboard.writeText).mock.calls[0]![0];
    expect(copiedText).toMatchInlineSnapshot(`
      "Traceback (most recent call last):
        File "app/main.py", line 42, in handle
      NestedError: nested cause

      Traceback (most recent call last):
        File "app/main.py", line 42, in handle
      RootError: root cause"
    `);
  });

  it('renders raw view for a single exception', async () => {
    const {event, stacktrace} = makeStackTraceData();
    render(
      <IssueStackTrace
        event={event}
        values={[
          {
            type: 'ValueError',
            value: 'list index out of range',
            module: 'raven.base',
            mechanism: {handled: false, type: 'generic'},
            stacktrace,
            rawStacktrace: null,
            threadId: null,
          },
        ]}
      />
    );

    expect(await screen.findByText('ValueError')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Display options'}));
    await userEvent.click(await screen.findByRole('option', {name: 'Raw Stack Trace'}));

    // Exception header should not render in raw view
    expect(screen.queryByText('ValueError')).not.toBeInTheDocument();
    // Raw text should be in a pre element
    expect(screen.getByText(/raven\/base\.py/)).toBeInTheDocument();
  });

  it('renders raw view as flat text for chained exceptions', async () => {
    const {event, stacktrace} = makeStackTraceData();
    render(
      <IssueStackTrace
        event={event}
        values={[
          {
            type: 'RootError',
            value: 'root cause',
            module: 'app.main',
            mechanism: {handled: false, type: 'generic'},
            stacktrace,
            rawStacktrace: null,
            threadId: null,
          },
          {
            type: 'NestedError',
            value: 'nested cause',
            module: 'app.nested',
            mechanism: {handled: false, type: 'generic'},
            stacktrace,
            rawStacktrace: null,
            threadId: null,
          },
        ]}
      />
    );

    expect(await screen.findByText('RootError')).toBeInTheDocument();
    expect(screen.getByText('NestedError')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Display options'}));
    await userEvent.click(await screen.findByRole('option', {name: 'Raw Stack Trace'}));

    expect(screen.queryByText(/chained exception/)).not.toBeInTheDocument();
    expect(screen.getByText(/RootError: root cause/)).toBeInTheDocument();
    expect(screen.getByText(/NestedError: nested cause/)).toBeInTheDocument();
  });

  it('does not reverse exception order in raw view', async () => {
    const {event, stacktrace} = makeStackTraceData();
    render(
      <IssueStackTrace
        event={event}
        values={[
          {
            type: 'FirstError',
            value: 'first',
            module: null,
            mechanism: {handled: false, type: 'generic'},
            stacktrace,
            rawStacktrace: null,
            threadId: null,
          },
          {
            type: 'SecondError',
            value: 'second',
            module: null,
            mechanism: {handled: false, type: 'generic'},
            stacktrace,
            rawStacktrace: null,
            threadId: null,
          },
        ]}
      />
    );

    await userEvent.click(await screen.findByRole('button', {name: 'Display options'}));
    await userEvent.click(await screen.findByRole('option', {name: 'Raw Stack Trace'}));

    const rawText = await screen.findByText(/FirstError: first/);
    const pre = rawText.closest('pre')!;
    const firstIdx = pre.textContent.indexOf('FirstError: first');
    const secondIdx = pre.textContent.indexOf('SecondError: second');
    expect(firstIdx).toBeLessThan(secondIdx);
  });

  describe('standalone stacktrace prop', () => {
    it('renders frame rows for a standalone stacktrace', async () => {
      const {event, stacktrace} = makeStackTraceData();

      render(
        <IssueStackTrace
          event={event}
          stacktrace={stacktrace}
          projectSlug="project-slug"
        />
      );

      expect(await screen.findByText('Stack Trace')).toBeInTheDocument();
      await waitFor(() => {
        expect(screen.getAllByTestId('core-stacktrace-frame-row').length).toBeGreaterThan(
          0
        );
      });
    });

    it('collapses the registers of a frame that shows extracted variables', async () => {
      const {event, stacktrace} = makeCopyTestData();
      stacktrace.registers = {x0: '0x0000000000000001'};
      stacktrace.frames = [
        FrameFixture({
          filename: 'variables_crash.c',
          function: 'crash',
          lineNo: 45,
          platform: undefined,
          context: [[45, 'null_player->id = 999;']],
          vars: {crash_float: {kind: 'local', type: 'float', value: 25.5}},
        }),
      ];

      render(
        <IssueStackTrace
          event={{...event, platform: 'native'}}
          stacktrace={stacktrace}
          projectSlug="project-slug"
        />,
        {organization: OrganizationFixture({features: ['native-variable-extraction']})}
      );

      const toggle = await screen.findByRole('button', {
        name: 'Registers',
        expanded: false,
      });
      expect(screen.getByText('crash_float')).toBeInTheDocument();
      expect(screen.queryByText('x0')).not.toBeInTheDocument();

      await userEvent.click(toggle);
      expect(screen.getByText('x0')).toBeInTheDocument();
    });

    it('does not include spurious exception header when copying as text', async () => {
      const {event, stacktrace} = makeCopyTestData();

      render(
        <IssueStackTrace
          event={event}
          stacktrace={stacktrace}
          projectSlug="project-slug"
        />
      );

      await userEvent.click(await screen.findByRole('button', {name: 'Copy as'}));
      await userEvent.click(await screen.findByRole('menuitemradio', {name: 'Text'}));

      const copiedText = jest.mocked(navigator.clipboard.writeText).mock.calls[0]![0];
      expect(copiedText).toMatchInlineSnapshot(`
        "Traceback (most recent call last):
          File "app/main.py", line 42, in handle"
      `);
    });

    it('returns null when stacktrace has no frames', () => {
      const {event} = makeStackTraceData();
      const emptyStacktrace: StacktraceType = {
        frames: [],
        framesOmitted: null,
        hasSystemFrames: false,
        registers: null,
      };

      const {container} = render(
        <IssueStackTrace
          event={event}
          stacktrace={emptyStacktrace}
          projectSlug="project-slug"
        />
      );

      expect(container).toBeEmptyDOMElement();
    });
  });

  it('fetches and renders SCM source context for frames without embedded context', async () => {
    const {event, stacktrace} = makeCopyTestData();
    const organization = OrganizationFixture();
    const project = DetailedProjectFixture({
      id: '1',
      slug: 'project-slug',
      scmSourceContextEnabled: true,
    });
    ProjectsStore.loadInitialData([project]);

    MockApiClient.addMockResponse({
      url: '/projects/org-slug/project-slug/',
      body: project,
    });

    const sourceContextRequest = MockApiClient.addMockResponse({
      url: '/projects/org-slug/project-slug/stacktrace-source-context/',
      body: {context: [[42, 'def handle():']], sourceUrl: null, error: null},
    });

    render(
      <IssueStackTrace
        event={event}
        projectSlug="project-slug"
        values={[
          {
            type: 'RuntimeError',
            value: 'broke',
            module: null,
            mechanism: {handled: false, type: 'generic'},
            stacktrace,
            rawStacktrace: null,
            threadId: null,
          },
        ]}
      />,
      {organization}
    );

    expect(await screen.findByText('def handle():')).toBeInTheDocument();
    expect(sourceContextRequest).toHaveBeenCalled();
  });

  describe('exception groups', () => {
    function makeExceptionGroupValues(): {
      event: ReturnType<typeof EventFixture>;
      values: Extract<Parameters<typeof IssueStackTrace>[0], {values: unknown}>['values'];
    } {
      const {stacktrace, event} = makeStackTraceData();
      const minimalStacktrace: StacktraceWithFrames = {
        ...stacktrace,
        frames: [stacktrace.frames[stacktrace.frames.length - 1]!],
      };

      return {
        event,
        values: [
          {
            type: 'ExceptionGroup',
            value: 'root group',
            module: null,
            mechanism: {
              handled: true,
              type: 'chained',
              exception_id: 0,
              is_exception_group: true,
            },
            stacktrace: minimalStacktrace,
            threadId: null,
            rawStacktrace: null,
          },
          {
            type: 'ValueError',
            value: 'value error',
            module: null,
            mechanism: {handled: true, type: 'chained', exception_id: 1, parent_id: 0},
            stacktrace: minimalStacktrace,
            threadId: null,
            rawStacktrace: null,
          },
          {
            type: 'NestedGroup',
            value: 'nested group',
            module: null,
            mechanism: {
              handled: true,
              type: 'chained',
              exception_id: 2,
              parent_id: 0,
              is_exception_group: true,
            },
            stacktrace: minimalStacktrace,
            threadId: null,
            rawStacktrace: null,
          },
          {
            type: 'TypeError',
            value: 'type error',
            module: null,
            mechanism: {handled: true, type: 'chained', exception_id: 3, parent_id: 2},
            stacktrace: minimalStacktrace,
            threadId: null,
            rawStacktrace: null,
          },
          {
            type: 'KeyError',
            value: 'key error',
            module: null,
            mechanism: {handled: true, type: 'chained', exception_id: 4, parent_id: 2},
            stacktrace: minimalStacktrace,
            threadId: null,
            rawStacktrace: null,
          },
        ],
      };
    }

    it('hides children of non-root exception groups by default', async () => {
      const {event, values} = makeExceptionGroupValues();
      render(<IssueStackTrace event={event} values={values} />);

      expect(await screen.findByText('ExceptionGroup')).toBeInTheDocument();
      expect(screen.getByText('ValueError')).toBeInTheDocument();
      expect(screen.getByText('NestedGroup')).toBeInTheDocument();

      expect(screen.queryByText('TypeError')).not.toBeInTheDocument();
      expect(screen.queryByText('KeyError')).not.toBeInTheDocument();
    });

    it('toggles hidden exception group children on button click', async () => {
      const {event, values} = makeExceptionGroupValues();
      render(<IssueStackTrace event={event} values={values} />);

      expect(await screen.findByText('ExceptionGroup')).toBeInTheDocument();
      expect(screen.queryByText('TypeError')).not.toBeInTheDocument();

      await userEvent.click(
        screen.getByRole('button', {name: 'Show 2 related exceptions'})
      );

      expect(screen.getByText('TypeError')).toBeInTheDocument();
      expect(screen.getByText('KeyError')).toBeInTheDocument();

      await userEvent.click(
        screen.getByRole('button', {name: 'Hide 2 related exceptions'})
      );

      expect(screen.queryByText('TypeError')).not.toBeInTheDocument();
      expect(screen.queryByText('KeyError')).not.toBeInTheDocument();
    });

    it('renders related exceptions tree for exception groups', async () => {
      const {event, values} = makeExceptionGroupValues();
      render(<IssueStackTrace event={event} values={values} />);

      expect(await screen.findByText('ExceptionGroup')).toBeInTheDocument();
      expect(screen.getAllByTestId('related-exceptions-tree')).toHaveLength(2);
    });
  });

  describe('shared issue', () => {
    it('renders a single exception', async () => {
      const {event, stacktrace} = makeStackTraceData();
      render(
        <IssueStackTrace
          isShared
          event={event}
          values={[
            {
              type: 'ValueError',
              value: 'list index out of range',
              module: 'raven.base',
              mechanism: {handled: false, type: 'generic'},
              stacktrace,
              threadId: null,
              rawStacktrace: null,
            },
          ]}
        />
      );

      expect(await screen.findByText('ValueError')).toBeInTheDocument();
      expect(screen.getByText('list index out of range')).toBeInTheDocument();
      expect(screen.getAllByTestId('core-stacktrace-frame-row').length).toBeGreaterThan(
        0
      );
    });

    it('renders a standalone stack trace', async () => {
      const {event, stacktrace} = makeStackTraceData();
      render(<IssueStackTrace isShared event={event} stacktrace={stacktrace} />);

      expect(await screen.findByText('Stack Trace')).toBeInTheDocument();
      expect(screen.getAllByTestId('core-stacktrace-frame-row').length).toBeGreaterThan(
        0
      );
    });
  });
});
