import {EventFixture} from 'sentry-fixture/event';
import {EventStacktraceFrameFixture} from 'sentry-fixture/eventStacktraceFrame';
import {GroupFixture} from 'sentry-fixture/group';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {DetailedProjectFixture} from 'sentry-fixture/project';

import {render, screen, userEvent, within} from 'sentry-test/reactTestingLibrary';

import {IssueThreadStackTrace} from 'sentry/components/stackTrace/native/issueThreadStackTrace';
import {ProjectsStore} from 'sentry/stores/projectsStore';
import type {Event, ExceptionValue, Thread} from 'sentry/types/event';
import {EntryType} from 'sentry/types/event';
import type {PlatformKey} from 'sentry/types/platform';
import type {StacktraceType} from 'sentry/types/stacktrace';
import {localStorageWrapper} from 'sentry/utils/localStorage';

// Thread stack traces only render with the native stack trace flag.
const organization = OrganizationFixture({
  slug: 'org-slug',
  features: ['issue-details-native-stack-trace'],
});
const project = DetailedProjectFixture({slug: 'project-slug'});
const storageKey = `issue-details-stracktrace-display-${organization.slug}-${project.slug}`;

function makeStacktrace(functionName: string): StacktraceType {
  return {
    framesOmitted: null,
    hasSystemFrames: true,
    registers: null,
    frames: [
      EventStacktraceFrameFixture({
        function: 'system_start',
        inApp: false,
        instructionAddr: '0x100000100',
        package: '/usr/lib/system/libsystem.dylib',
        platform: 'cocoa',
      }),
      EventStacktraceFrameFixture({
        function: functionName,
        inApp: true,
        instructionAddr: '0x100001000',
        package: '/build/CrashyApp.app/CrashyApp',
        platform: 'cocoa',
        rawFunction: `${functionName}(Any) -> ()`,
      }),
    ],
  };
}

function makeJavascriptStacktrace(functionName: string): StacktraceType {
  return {
    framesOmitted: null,
    hasSystemFrames: true,
    registers: null,
    frames: [
      EventStacktraceFrameFixture({
        absPath: 'app/screens/Home.tsx',
        colNo: 18,
        filename: 'app/screens/Home.tsx',
        function: functionName,
        inApp: true,
        instructionAddr: null,
        lineNo: 42,
        module: 'app.screens.Home',
        package: null,
        platform: 'javascript',
      }),
    ],
  };
}

function makeThread(overrides: Partial<Thread>): Thread {
  return {
    crashed: false,
    current: false,
    id: 1,
    name: 'main',
    rawStacktrace: null,
    stacktrace: makeStacktrace('ViewController.causeCrash'),
    ...overrides,
  };
}

function makeEvent(threads: Thread[], platform: PlatformKey = 'cocoa'): Event {
  return EventFixture({
    id: 'event-id',
    eventID: 'event-id',
    projectID: project.id,
    platform,
    entries: [
      {
        type: EntryType.EXCEPTION,
        data: {
          excOmitted: null,
          hasSystemFrames: true,
          values: [
            {
              mechanism: null,
              module: null,
              rawStacktrace: null,
              stacktrace: threads[0]!.stacktrace,
              threadId: threads[0]!.id,
              type: 'EXC_BAD_ACCESS',
              value: 'Attempted to dereference null pointer',
            },
          ],
        },
      },
      {type: EntryType.THREADS, data: {values: threads}},
    ],
  });
}

function getExceptionEntry(event: Event) {
  const exceptionEntry = event.entries.find(entry => entry.type === EntryType.EXCEPTION);
  if (!exceptionEntry) {
    throw new Error('Expected exception entry');
  }
  return exceptionEntry;
}

function getExceptionValues(event: Event): ExceptionValue[] {
  return getExceptionEntry(event).data.values ?? [];
}

function setExceptionValues(event: Event, values: ExceptionValue[]) {
  getExceptionEntry(event).data.values = values;
}

/**
 * Thread 7 crashed with an exception that relies on the thread's frames, thread 8
 * has its own exception, thread 9 has none, and one exception has no thread.
 */
function makeMixedThreadExceptionEvent(platform: PlatformKey) {
  const event = makeEvent(
    [
      makeThread({crashed: true, id: 7}),
      makeThread({id: 8, name: 'worker', stacktrace: makeStacktrace('Worker.run')}),
      makeThread({id: 9, name: 'idle', stacktrace: makeStacktrace('Idle.wait')}),
    ],
    platform
  );
  const exception = getExceptionValues(event)[0]!;
  setExceptionValues(event, [
    {
      ...exception,
      type: 'CauseError',
      value: 'Original failure',
      threadId: null,
      stacktrace: makeStacktrace('Cause.frame'),
    },
    {
      ...exception,
      type: 'ExampleError',
      value: 'Example failure',
      threadId: 7,
      stacktrace: null,
    },
    {
      ...exception,
      type: 'SecondError',
      value: 'Second failure',
      threadId: 8,
      stacktrace: makeStacktrace('Second.frame'),
    },
  ]);
  return event;
}

function renderThreadStackTrace(
  event: Event,
  {initialCollapse}: {initialCollapse?: boolean} = {}
) {
  const threadsEntry = event.entries.find(entry => entry.type === EntryType.THREADS)!;

  return render(
    <IssueThreadStackTrace
      initialCollapse={initialCollapse}
      data={threadsEntry.data}
      event={event}
      projectSlug={project.slug}
    />,
    {organization}
  );
}

describe('IssueThreadStackTrace', () => {
  beforeEach(() => {
    MockApiClient.clearMockResponses();
    MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/`,
      body: project,
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/sentry-app-components/`,
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/stacktrace-link/`,
      body: {config: null, sourceUrl: null, integrations: []},
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/prompts-activity/`,
      body: {dismissed_ts: undefined, snoozed_ts: undefined},
    });
    ProjectsStore.loadInitialData([project]);
    localStorageWrapper.removeItem(storageKey);
    Object.assign(navigator, {
      clipboard: {writeText: jest.fn().mockResolvedValue(undefined)},
    });
  });

  it('restores raw and minified choices made on a JavaScript thread in a native event', async () => {
    const event = makeEvent([
      makeThread({crashed: true, id: 7}),
      makeThread({
        id: 8,
        name: 'js-bundle',
        stacktrace: makeJavascriptStacktrace('Home.onMount'),
        rawStacktrace: makeJavascriptStacktrace('a'),
      }),
    ]);
    const {unmount} = renderThreadStackTrace(event);

    await userEvent.click(screen.getByRole('button', {name: 'Next Thread'}));
    expect(await screen.findByText('Home.onMount')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Display options'}));
    await userEvent.click(screen.getByRole('option', {name: 'Minified'}));
    await userEvent.keyboard('{Escape}');
    expect(await screen.findByText('a')).toBeInTheDocument();
    expect(screen.queryByText('Home.onMount')).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Display options'}));
    await userEvent.click(screen.getByRole('option', {name: 'Raw Stack Trace'}));
    await userEvent.keyboard('{Escape}');
    expect(
      screen.getByText('at a (app/screens/Home.tsx:42:18)', {selector: 'pre'})
    ).toBeInTheDocument();

    unmount();
    // The native thread initially selected after remount uses its Apple report.
    MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/events/${event.id}/apple-crash-report`,
      body: 'Native crash report',
    });
    renderThreadStackTrace(event);
    await userEvent.click(screen.getByRole('button', {name: 'Next Thread'}));

    expect(
      await screen.findByText('at a (app/screens/Home.tsx:42:18)', {selector: 'pre'})
    ).toBeInTheDocument();
    expect(screen.queryByText(/Home.onMount/)).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Display options'}));
    expect(screen.getByRole('option', {name: 'Raw Stack Trace'})).toHaveAttribute(
      'aria-selected',
      'true'
    );
    expect(screen.getByRole('option', {name: 'Minified'})).toHaveAttribute(
      'aria-selected',
      'true'
    );
  });

  it.each([
    {threadCount: 1, sectionKey: 'threads'},
    {threadCount: 2, sectionKey: 'stacktrace'},
  ])(
    'uses the legacy $sectionKey section for $threadCount thread(s)',
    async ({threadCount, sectionKey}) => {
      const threads = [
        makeThread({crashed: true, id: 7}),
        makeThread({id: 8, name: 'worker', stacktrace: makeStacktrace('Worker.run')}),
      ].slice(0, threadCount);

      renderThreadStackTrace(makeEvent(threads));

      expect(await screen.findByTestId(sectionKey)).toHaveAttribute('id', sectionKey);
    }
  );

  it('renders thread controls and metadata from context', async () => {
    const event = makeEvent([
      makeThread({
        crashed: true,
        heldLocks: {
          '0x0d3a2f0a': {
            address: '0x0d3a2f0a',
            class_name: 'Object',
            package_name: 'java.lang',
            thread_id: 11,
            type: 8,
          },
        },
        id: 7,
        state: 'BLOCKED',
      }),
      makeThread({
        id: 8,
        name: 'worker',
        stacktrace: makeStacktrace('Worker.run'),
        state: 'TIMED_WAITING',
      }),
    ]);

    renderThreadStackTrace(event);

    const threadSelector = await screen.findByTestId('thread-selector');
    expect(threadSelector).toHaveTextContent('Thread #7');
    expect(within(threadSelector).getByText('main')).toBeInTheDocument();
    expect(screen.getByText('Threads')).toBeInTheDocument();
    expect(screen.getByText('Thread State')).toBeInTheDocument();
    expect(screen.getByText('Thread Tags')).toBeInTheDocument();
    expect(screen.getByText('yes')).toBeInTheDocument();
    expect(screen.getAllByText('Blocked')).toHaveLength(2);
    expect(
      screen.getAllByText('waiting to lock <0x0d3a2f0a> held by thread 11')
    ).toHaveLength(2);

    expect(screen.getByRole('heading', {name: 'EXC_BAD_ACCESS'})).toBeInTheDocument();
    expect(screen.getByText('Attempted to dereference null pointer')).toBeInTheDocument();
    expect(screen.getByText('ViewController.causeCrash')).toBeInTheDocument();
  });

  it('renders git provider banner for exception-backed native threads', async () => {
    const event = makeEvent([makeThread({crashed: true, id: 7})]);

    renderThreadStackTrace(event);

    expect(await screen.findByText('Connect with Git Providers')).toBeInTheDocument();
  });

  it('does not render git provider banner for thread-only native stack traces', async () => {
    const event = makeEvent([makeThread({crashed: true, id: 7})]);
    event.entries = event.entries.filter(entry => entry.type !== EntryType.EXCEPTION);

    renderThreadStackTrace(event);

    expect(await screen.findByText('ViewController.causeCrash')).toBeInTheDocument();
    expect(screen.queryByText('Connect with Git Providers')).not.toBeInTheDocument();
  });

  it('changes the active thread without prop plumbing', async () => {
    const event = makeEvent([
      makeThread({crashed: true, id: 7}),
      makeThread({id: 8, name: 'worker', stacktrace: makeStacktrace('Worker.run')}),
    ]);

    renderThreadStackTrace(event);

    const threadSelector = await screen.findByTestId('thread-selector');
    expect(threadSelector).toHaveTextContent('Thread #7');
    expect(screen.getByText('ViewController.causeCrash')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Next Thread'}));

    expect(await screen.findByText('Worker.run')).toBeInTheDocument();
    expect(screen.getByTestId('thread-selector')).toHaveTextContent('Thread #8');
    expect(screen.queryByText('ViewController.causeCrash')).not.toBeInTheDocument();
  });

  it('keeps thread navigation focused across trace types and missing stacks', async () => {
    const event = makeEvent([
      makeThread({crashed: true, id: 7}),
      makeThread({id: 8, name: 'worker', stacktrace: makeStacktrace('Worker.run')}),
      makeThread({
        id: 9,
        name: 'js-bundle',
        stacktrace: makeJavascriptStacktrace('Home.onMount'),
      }),
      makeThread({id: 10, name: 'empty', stacktrace: null}),
    ]);

    renderThreadStackTrace(event);

    const nextThread = await screen.findByRole('button', {name: 'Next Thread'});
    for (const frame of [
      'Worker.run',
      'Home.onMount',
      'No stack trace available',
      'ViewController.causeCrash',
    ]) {
      await userEvent.click(nextThread);

      expect(await screen.findByText(frame)).toBeInTheDocument();
      expect(nextThread).toHaveFocus();
    }
  });

  it('marks a crashed thread without a stack trace as errored', async () => {
    const event = makeEvent([makeThread({crashed: true, id: 7, stacktrace: null})]);
    event.entries = event.entries.filter(entry => entry.type !== EntryType.EXCEPTION);

    renderThreadStackTrace(event);

    expect(await screen.findByText('Thread Errored')).toBeInTheDocument();
  });

  it.each([true, false])(
    'resets frame state when changing threads (exception-backed: %s)',
    async hasException => {
      const firstStacktrace = makeStacktrace('FirstThread.run');
      firstStacktrace.frames![1] = EventStacktraceFrameFixture({
        ...firstStacktrace.frames![1],
        context: [[42, 'first thread source']],
        lineNo: 42,
      });
      const secondStacktrace = makeStacktrace('SecondThread.run');
      secondStacktrace.frames![1] = EventStacktraceFrameFixture({
        ...secondStacktrace.frames![1],
        context: [[84, 'second thread source']],
        lineNo: 84,
      });
      const event = makeEvent([
        makeThread({crashed: true, id: 7, stacktrace: firstStacktrace}),
        makeThread({id: 8, name: 'worker', stacktrace: secondStacktrace}),
      ]);
      if (!hasException) {
        event.entries = event.entries.filter(entry => entry.type !== EntryType.EXCEPTION);
      }

      renderThreadStackTrace(event);

      const firstHeader = (
        await screen.findByText('FirstThread.run')
      ).closest<HTMLElement>('[data-test-id="native-stack-trace-frame-title"]')!;
      await userEvent.click(
        within(firstHeader).getByRole('button', {name: 'Collapse frame details'})
      );
      expect(
        within(firstHeader).getByRole('button', {name: 'Expand frame details'})
      ).toBeInTheDocument();

      await userEvent.click(screen.getByRole('button', {name: 'Next Thread'}));

      const secondHeader = (
        await screen.findByText('SecondThread.run')
      ).closest<HTMLElement>('[data-test-id="native-stack-trace-frame-title"]')!;
      expect(
        within(secondHeader).getByRole('button', {name: 'Collapse frame details'})
      ).toHaveAttribute('aria-expanded', 'true');
    }
  );

  it('starts the section collapsed with initialCollapse and allows expanding it', async () => {
    const event = makeEvent([
      makeThread({
        crashed: true,
        id: 7,
        stacktrace: makeStacktrace('ViewController.causeCrash'),
      }),
    ]);

    renderThreadStackTrace(event, {initialCollapse: true});

    expect(screen.queryByText('ViewController.causeCrash')).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'View Stack Trace Section'}));

    expect(await screen.findByText('ViewController.causeCrash')).toBeVisible();
  });

  it('renders non-native active threads with the generic stack trace rows', async () => {
    const event = makeEvent([
      makeThread({crashed: true, id: 7}),
      makeThread({
        id: 8,
        name: 'js-bundle',
        stacktrace: makeJavascriptStacktrace('Home.onMount'),
      }),
    ]);

    renderThreadStackTrace(event);

    await userEvent.click(screen.getByRole('button', {name: 'Next Thread'}));

    expect(await screen.findByText('Home.onMount')).toBeInTheDocument();
    expect(screen.getByTestId('thread-selector')).toHaveTextContent('Thread #8');
    expect(screen.getAllByTestId('core-stacktrace-frame-title')).toHaveLength(1);
    expect(screen.queryAllByTestId('native-stack-trace-frame-title')).toHaveLength(0);
  });

  it('keeps grouping frames visible in most relevant view', async () => {
    const event = makeEvent([
      makeThread({
        crashed: true,
        id: 7,
        stacktrace: {
          framesOmitted: null,
          hasSystemFrames: true,
          registers: null,
          frames: [
            EventStacktraceFrameFixture({
              function: 'grouping_frame',
              inApp: false,
              instructionAddr: '0x100000100',
              minGroupingLevel: 0,
              package: '/usr/lib/system/libsystem.dylib',
              platform: 'cocoa',
            }),
            EventStacktraceFrameFixture({
              function: 'lead_frame',
              inApp: false,
              instructionAddr: '0x100000200',
              package: '/usr/lib/system/libsystem.dylib',
              platform: 'cocoa',
            }),
            EventStacktraceFrameFixture({
              function: 'app_frame',
              inApp: true,
              instructionAddr: '0x100001000',
              package: '/build/CrashyApp.app/CrashyApp',
              platform: 'cocoa',
            }),
          ],
        },
      }),
    ]);

    MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/events/${event.id}/committers/`,
      body: {committers: []},
    });
    const threadsEntry = event.entries.find(entry => entry.type === EntryType.THREADS)!;
    render(
      <IssueThreadStackTrace
        data={threadsEntry.data}
        event={event}
        group={GroupFixture({metadata: {current_level: 0}})}
        projectSlug={project.slug}
      />,
      {organization}
    );

    expect(await screen.findByText('grouping_frame')).toBeInTheDocument();
    expect(
      screen.getByLabelText('This frame is repeated in every event of this issue')
    ).toBeInTheDocument();
  });

  it('passes native frame header metadata for active thread stack traces', async () => {
    const event = makeEvent([makeThread({crashed: true, id: 7})]);
    event._meta = {
      entries: {
        0: {
          data: {
            values: {
              0: {
                stacktrace: {
                  frames: {
                    1: {
                      function: {
                        '': {
                          chunks: [
                            {
                              type: 'redaction',
                              text: '<redacted>',
                              rule_id: 'project:0',
                              remark: 's',
                            },
                            {type: 'text', text: '', rule_id: ''},
                          ],
                        },
                      },
                    },
                  },
                },
              },
            },
          },
        },
      },
    } as Event['_meta'];

    renderThreadStackTrace(event);

    expect(await screen.findByText('<redacted>')).toBeInTheDocument();
    expect(screen.queryByText('ViewController.causeCrash')).not.toBeInTheDocument();
  });

  it('uses sparse thread metadata for a thread without an exception', async () => {
    const event = makeEvent([
      makeThread({crashed: true, id: 7}),
      makeThread({id: 8, name: 'worker', stacktrace: makeStacktrace('Worker.run')}),
    ]);
    event._meta = {
      entries: {
        1: {
          data: {
            values: {
              1: {
                stacktrace: {
                  frames: {
                    1: {
                      function: {
                        '': {
                          chunks: [
                            {
                              type: 'redaction',
                              text: '<redacted worker>',
                              rule_id: 'project:0',
                              remark: 's',
                            },
                            {type: 'text', text: '', rule_id: ''},
                          ],
                        },
                      },
                    },
                  },
                },
              },
            },
          },
        },
      },
    } as Event['_meta'];

    renderThreadStackTrace(event);

    expect(await screen.findByText('ViewController.causeCrash')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Next Thread'}));
    expect(await screen.findByText('<redacted worker>')).toBeInTheDocument();
    expect(screen.queryByText('Worker.run')).not.toBeInTheDocument();
  });

  it('renders chained exceptions for exception-backed native threads', async () => {
    const event = makeEvent([makeThread({crashed: true, id: 7})]);
    setExceptionValues(event, [
      {
        mechanism: null,
        module: null,
        rawStacktrace: null,
        stacktrace: makeStacktrace('Outer.frame'),
        threadId: 7,
        type: 'OuterError',
        value: 'outer failure',
      },
      {
        mechanism: null,
        module: null,
        rawStacktrace: null,
        stacktrace: makeStacktrace('Inner.frame'),
        threadId: 7,
        type: 'InnerError',
        value: 'inner failure',
      },
    ]);

    renderThreadStackTrace(event);

    expect(
      await screen.findByText('There are 2 chained exceptions in this event.')
    ).toBeInTheDocument();
    expect(screen.getByText('OuterError')).toBeInTheDocument();
    expect(screen.getByText('InnerError')).toBeInTheDocument();
    expect(screen.getByText('outer failure')).toBeInTheDocument();
    expect(screen.getByText('inner failure')).toBeInTheDocument();
  });

  it('renders available chained exception stack traces when the active exception has no stack trace', async () => {
    const event = makeEvent([makeThread({crashed: true, id: 7, stacktrace: null})]);
    setExceptionValues(event, [
      {
        mechanism: null,
        module: null,
        rawStacktrace: null,
        stacktrace: null,
        threadId: 7,
        type: 'OuterError',
        value: 'outer failure without stacktrace',
      },
      {
        mechanism: null,
        module: null,
        rawStacktrace: null,
        stacktrace: makeStacktrace('Inner.frame'),
        threadId: 7,
        type: 'InnerError',
        value: 'inner failure',
      },
    ]);

    renderThreadStackTrace(event);

    expect(await screen.findByText('InnerError')).toBeInTheDocument();
    expect(screen.getByText('inner failure')).toBeInTheDocument();
    expect(screen.getByText('Inner.frame')).toBeInTheDocument();
    // The crashed thread's own fallback does not replace the exception chain.
    expect(screen.queryByText('Thread Errored')).not.toBeInTheDocument();
  });

  it('copies unsymbolicated thread frames with the matching exception', async () => {
    const event = makeEvent([
      makeThread({
        crashed: true,
        id: 7,
        rawStacktrace: makeStacktrace('raw_crash_symbol'),
      }),
    ]);
    setExceptionValues(event, [
      {...getExceptionValues(event)[0]!, stacktrace: null, rawStacktrace: null},
    ]);

    renderThreadStackTrace(event);

    await userEvent.click(screen.getByRole('button', {name: 'Display options'}));
    await userEvent.click(await screen.findByRole('option', {name: 'Unsymbolicated'}));

    await userEvent.click(screen.getByRole('button', {name: 'Copy as'}));
    await userEvent.click(await screen.findByRole('menuitemradio', {name: 'Text'}));

    const copiedText = jest.mocked(navigator.clipboard.writeText).mock.calls[0]![0];
    expect(copiedText).toContain('EXC_BAD_ACCESS: Attempted to dereference null pointer');
    expect(copiedText).not.toContain('Thread: main');
    expect(copiedText).toContain('CrashyApp');
    expect(copiedText).toContain('0x100001000');
    expect(copiedText).toContain('raw_crash_symbol');
    expect(copiedText).toContain('libsystem');
    expect(copiedText).not.toContain('ViewController.causeCrash');
    expect(copiedText).not.toContain('undefined');
    expect(copiedText.indexOf('raw_crash_symbol')).toBeLessThan(
      copiedText.indexOf('system_start')
    );
  });

  it('copies the active exception stack trace for exception-backed native threads', async () => {
    const event = makeEvent([
      makeThread({crashed: true, id: 7, stacktrace: makeStacktrace('Thread.onlyFrame')}),
    ]);
    getExceptionValues(event)[0]!.stacktrace = makeStacktrace('Exception.visibleFrame');

    renderThreadStackTrace(event);

    expect(await screen.findByText('Exception.visibleFrame')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Copy as'}));
    await userEvent.click(await screen.findByRole('menuitemradio', {name: 'Text'}));

    const copiedText = jest.mocked(navigator.clipboard.writeText).mock.calls[0]![0];
    expect(copiedText).toContain('Exception.visibleFrame');
    expect(copiedText).toContain('EXC_BAD_ACCESS: Attempted to dereference null pointer');
    expect(copiedText).not.toContain('Thread.onlyFrame');
  });

  it('copies a thread without an exception entry with its name', async () => {
    const event = makeEvent([makeThread({crashed: true, id: 7, name: 'worker'})]);
    event.entries = event.entries.filter(entry => entry.type !== EntryType.EXCEPTION);

    renderThreadStackTrace(event);

    await userEvent.click(screen.getByRole('button', {name: 'Copy as'}));
    await userEvent.click(await screen.findByRole('menuitemradio', {name: 'Text'}));

    const copiedText = jest.mocked(navigator.clipboard.writeText).mock.calls[0]![0];
    expect(copiedText).toMatch(/^Thread: worker\n/);
    expect(copiedText).toContain('ViewController.causeCrash');
  });

  it('copies only the selected thread and unassigned exceptions', async () => {
    const event = makeMixedThreadExceptionEvent('cocoa');

    renderThreadStackTrace(event);

    const copyText = async () => {
      await userEvent.click(screen.getByRole('button', {name: 'Copy as'}));
      await userEvent.click(await screen.findByRole('menuitemradio', {name: 'Text'}));
      return jest.mocked(navigator.clipboard.writeText).mock.lastCall![0];
    };

    // The crashed thread gets its own exception, filled in with the thread's frames.
    let copiedText = await copyText();
    expect(copiedText).toContain('CauseError: Original failure');
    expect(copiedText).toContain('ExampleError: Example failure');
    expect(copiedText).toContain('ViewController.causeCrash');
    expect(copiedText).not.toContain('SecondError');

    await userEvent.click(screen.getByRole('button', {name: 'Next Thread'}));
    copiedText = await copyText();
    expect(copiedText).toContain('CauseError: Original failure');
    expect(copiedText).toContain('SecondError: Second failure');
    expect(copiedText).not.toContain('ExampleError');

    // A thread without its own exception copies just its frames.
    await userEvent.click(screen.getByRole('button', {name: 'Next Thread'}));
    copiedText = await copyText();
    expect(copiedText).toMatch(/^Thread: idle\n/);
    expect(copiedText).toContain('Idle.wait');
    expect(copiedText).not.toContain('Error');
  });

  it('leaves out other threads exceptions in the raw view', async () => {
    localStorageWrapper.setItem(storageKey, JSON.stringify(['raw-stack-trace']));
    const event = makeMixedThreadExceptionEvent('c');

    renderThreadStackTrace(event);

    const rawText = await screen.findByText(/ExampleError/, {selector: 'pre'});
    expect(rawText).toHaveTextContent('CauseError: Original failure');
    expect(rawText).toHaveTextContent('ViewController.causeCrash');
    expect(rawText).not.toHaveTextContent('SecondError');
  });

  it('matches old raw thread logic for exception and non-exception threads', async () => {
    localStorageWrapper.setItem(storageKey, JSON.stringify(['raw-stack-trace']));
    const event = makeEvent([
      makeThread({crashed: true, id: 7}),
      makeThread({id: 8, name: 'worker', stacktrace: makeStacktrace('Worker.run')}),
    ]);
    event.eventID = 'event-uuid-not-used-for-this-endpoint';
    MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/events/${event.id}/apple-crash-report`,
      match: [MockApiClient.matchQuery({minified: 'false', thread_id: '7'})],
      body: `OS Version: iOS 15.5 (21A559)
Report Version: 104

Application Specific Information:
happyCustomer (Code: 1)

Thread 7 Crashed:
0   CrashyApp                        0x100001000 ViewController.causeCrash

Thread 7 crashed with ARM Thread State (64-bit):
    x0: 0x0000000000000000

Binary Images:
0x100000000 - 0x10000ffff CrashyApp arm64

EOF`,
    });

    renderThreadStackTrace(event);

    // Matches old ExceptionContent raw behavior: exception-backed native threads
    // render the full Apple crash report.
    expect(await screen.findByText(/OS Version:/)).toBeInTheDocument();
    expect(screen.getByText(/Application Specific Information:/)).toBeInTheDocument();
    expect(await screen.findByText(/Thread 7 Crashed:/)).toBeInTheDocument();
    expect(screen.getByText(/ViewController\.causeCrash/)).toBeInTheDocument();
    expect(screen.getByText(/Binary Images:/)).toBeInTheDocument();
    expect(
      screen.getByText(/Thread 7 crashed with ARM Thread State/)
    ).toBeInTheDocument();
    expect(screen.getByTestId('raw-stack-trace').tagName).toBe('PRE');
    expect(await screen.findByRole('button', {name: 'Download'})).toHaveAttribute(
      'href',
      '/api/0/projects/org-slug/project-slug/events/event-id/apple-crash-report?minified=false&thread_id=7&download=1'
    );

    await userEvent.click(screen.getByRole('button', {name: 'Next Thread'}));

    // Matches old StackTraceContent raw behavior: native threads without a
    // matching exception render formatted stacktrace frames, not a .crash report.
    expect(await screen.findByText(/Worker\.run/)).toBeInTheDocument();
    expect(screen.queryByText(/Thread 8/)).not.toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Download'})).toHaveAttribute(
      'href',
      '/api/0/projects/org-slug/project-slug/events/event-id/apple-crash-report?minified=false&thread_id=8&download=1'
    );
  });

  it('falls back to formatted raw frames when apple crash reports are unsupported', async () => {
    localStorageWrapper.setItem(storageKey, JSON.stringify(['raw-stack-trace']));
    const event = makeEvent([makeThread({crashed: true, id: 7})], 'c');

    renderThreadStackTrace(event);

    expect(await screen.findByText(/ViewController\.causeCrash/)).toBeInTheDocument();
    expect(screen.queryByRole('button', {name: 'Download'})).not.toBeInTheDocument();
  });

  it('renders stacktrace source links from issue frame actions', async () => {
    MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/stacktrace-link/`,
      body: {
        config: {provider: {key: 'github', name: 'GitHub'}},
        sourceUrl: 'https://github.com/getsentry/sentry/blob/main/raven/base.py',
        integrations: [],
      },
    });
    const event = makeEvent([makeThread({crashed: true, id: 7})]);

    renderThreadStackTrace(event);

    expect(
      await screen.findByRole('button', {name: 'Open this line in GitHub'})
    ).toHaveAttribute(
      'href',
      'https://github.com/getsentry/sentry/blob/main/raven/base.py#L303'
    );
  });

  it('keeps chained exceptions in raw view when Apple crash reports are unavailable', async () => {
    localStorageWrapper.setItem(storageKey, JSON.stringify(['raw-stack-trace']));
    const event = makeEvent([makeThread({crashed: true, id: 7})], 'c');
    const exception = getExceptionValues(event)[0]!;
    setExceptionValues(event, [
      {...exception, type: 'OuterError', stacktrace: makeStacktrace('Outer.frame')},
      {...exception, type: 'InnerError', stacktrace: makeStacktrace('Inner.frame')},
    ]);

    renderThreadStackTrace(event);

    expect(
      await screen.findByText(
        /OuterError[\s\S]*Outer.frame[\s\S]*InnerError[\s\S]*Inner.frame/
      )
    ).toBeInTheDocument();
    expect(screen.queryByRole('button', {name: 'Download'})).not.toBeInTheDocument();
  });

  it.each([false, true])(
    'uses inner exception display capabilities when the outer stack is missing: %s',
    async missingOuterStack => {
      const event = makeEvent([makeThread({crashed: true, id: 7, stacktrace: null})]);
      const exception = getExceptionValues(event)[0]!;
      const outer = makeStacktrace('Outer.frame');
      outer.frames = outer.frames!.map(frame => ({
        ...frame,
        rawFunction: null,
        instructionAddr: null,
        filename: null,
        absPath: null,
      }));
      const inner = makeStacktrace('Inner.frame');
      inner.frames![1]!.filename = 'inner.m';
      inner.frames![1]!.absPath = '/src/inner.m';
      setExceptionValues(event, [
        {...exception, type: 'OuterError', stacktrace: missingOuterStack ? null : outer},
        {...exception, type: 'InnerError', stacktrace: inner},
      ]);

      renderThreadStackTrace(event);

      await screen.findByText('Inner.frame');
      await userEvent.click(screen.getByRole('button', {name: 'Display options'}));
      for (const name of [
        'Absolute Addresses',
        'Absolute File Paths',
        'Verbose Function Names',
      ]) {
        expect(screen.getByRole('option', {name})).not.toHaveAttribute(
          'aria-disabled',
          'true'
        );
      }
      await userEvent.click(screen.getByRole('option', {name: 'Verbose Function Names'}));
      expect(await screen.findByText('Inner.frame(Any) -> ()')).toBeInTheDocument();
    }
  );

  it('applies the unsymbolicated preference only to threads that have raw frames', async () => {
    localStorageWrapper.setItem(storageKey, JSON.stringify(['minified']));
    const event = makeEvent([
      makeThread({crashed: true, id: 7}),
      makeThread({
        id: 8,
        name: 'worker',
        stacktrace: makeStacktrace('Worker.run'),
        rawStacktrace: makeStacktrace('Worker.raw'),
      }),
    ]);

    renderThreadStackTrace(event);

    expect(await screen.findByText('ViewController.causeCrash')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Next Thread'}));
    expect(await screen.findByText('Worker.raw')).toBeInTheDocument();
    expect(screen.queryByText('Worker.run')).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Previous Thread'}));
    expect(await screen.findByText('ViewController.causeCrash')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Next Thread'}));
    expect(await screen.findByText('Worker.raw')).toBeInTheDocument();
  });

  it('shows system-only threads in full without losing the requested view or order', async () => {
    const worker = makeStacktrace('Worker.run');
    worker.hasSystemFrames = false;
    worker.frames = worker.frames!.map(frame => ({...frame, inApp: false}));
    const event = makeEvent([
      makeThread({crashed: true, id: 7}),
      makeThread({id: 8, name: 'worker', stacktrace: worker}),
    ]);

    renderThreadStackTrace(event);

    await screen.findByText('ViewController.causeCrash');
    await userEvent.click(screen.getByRole('button', {name: 'Next Thread'}));
    expect(await screen.findByText('Worker.run')).toBeInTheDocument();
    expect(screen.getByText('system_start')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Display options'}));
    await userEvent.click(screen.getByRole('option', {name: 'Oldest'}));
    await userEvent.keyboard('{Escape}');
    await userEvent.click(screen.getByRole('button', {name: 'Previous Thread'}));
    await userEvent.click(screen.getByRole('button', {name: 'Display options'}));
    expect(screen.getByRole('option', {name: 'Most Relevant'})).toHaveAttribute(
      'aria-selected',
      'true'
    );
    expect(screen.getByRole('option', {name: 'Oldest'})).toHaveAttribute(
      'aria-selected',
      'true'
    );
    await userEvent.click(screen.getByRole('option', {name: 'Full Stack Trace'}));
    await userEvent.keyboard('{Escape}');
    await userEvent.click(screen.getByRole('button', {name: 'Next Thread'}));
    await userEvent.click(screen.getByRole('button', {name: 'Previous Thread'}));
    await userEvent.click(screen.getByRole('button', {name: 'Display options'}));
    expect(screen.getByRole('option', {name: 'Full Stack Trace'})).toHaveAttribute(
      'aria-selected',
      'true'
    );
  });

  it('keeps system-only threads in full after most relevant is selected', async () => {
    const worker = makeStacktrace('Worker.run');
    worker.hasSystemFrames = false;
    worker.frames = worker.frames!.map(frame => ({...frame, inApp: false}));
    const event = makeEvent([
      makeThread({crashed: true, id: 7}),
      makeThread({id: 8, name: 'worker', stacktrace: worker}),
    ]);

    renderThreadStackTrace(event);

    await screen.findByText('ViewController.causeCrash');
    await userEvent.click(screen.getByRole('button', {name: 'Display options'}));
    await userEvent.click(screen.getByRole('option', {name: 'Full Stack Trace'}));
    await userEvent.click(screen.getByRole('option', {name: 'Most Relevant'}));
    await userEvent.keyboard('{Escape}');
    await userEvent.click(screen.getByRole('button', {name: 'Next Thread'}));

    expect(await screen.findByText('Worker.run')).toBeInTheDocument();
    expect(screen.getByText('system_start')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Display options'}));
    expect(screen.getByRole('option', {name: 'Most Relevant'})).toHaveAttribute(
      'aria-disabled',
      'true'
    );
    expect(screen.getByRole('option', {name: 'Full Stack Trace'})).toHaveAttribute(
      'aria-selected',
      'true'
    );
  });
});
