import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {
  BreadcrumbLevelType,
  BreadcrumbType,
  type RawCrumb,
} from 'sentry/types/breadcrumbs';
import {mockElementSize} from 'sentry/utils/fixtures/virtualization';

import {BreadCrumbs} from './breadCrumbs';

const traceStart = new Date('2026-01-01T12:00:00.000Z').getTime();
const traceEnd = new Date('2026-01-01T12:00:05.000Z').getTime();

function makeCrumb(message: string, timestamp?: string): RawCrumb {
  return {
    message,
    category: 'console',
    level: BreadcrumbLevelType.INFO,
    type: BreadcrumbType.DEBUG,
    timestamp,
  };
}

const breadcrumbs = {
  values: [
    makeCrumb('long before trace', '2026-01-01T11:00:00.000Z'),
    makeCrumb('just before trace', '2026-01-01T11:59:59.500Z'),
    makeCrumb('during trace', '2026-01-01T12:00:02.000Z'),
    makeCrumb('just after trace', '2026-01-01T12:00:05.500Z'),
    makeCrumb('long after trace', '2026-01-01T13:00:00.000Z'),
  ],
};

describe('BreadCrumbs', () => {
  beforeEach(() => {
    mockElementSize({width: 0, height: 30});
  });

  it('hides breadcrumbs from outside the trace when given trace bounds', () => {
    render(
      <BreadCrumbs
        breadcrumbs={breadcrumbs}
        traceStart={traceStart}
        traceEnd={traceEnd}
      />
    );

    expect(screen.getByText('just before trace')).toBeInTheDocument();
    expect(screen.getByText('during trace')).toBeInTheDocument();
    expect(screen.getByText('just after trace')).toBeInTheDocument();
    expect(screen.queryByText('long before trace')).not.toBeInTheDocument();
    expect(screen.queryByText('long after trace')).not.toBeInTheDocument();
    expect(
      screen.getByText('Hiding 2 breadcrumbs from outside this trace.')
    ).toBeInTheDocument();
  });

  it('shows breadcrumbs from outside the trace when clicking show', async () => {
    render(
      <BreadCrumbs
        breadcrumbs={breadcrumbs}
        traceStart={traceStart}
        traceEnd={traceEnd}
      />
    );

    await userEvent.click(
      screen.getByRole('button', {name: 'Show breadcrumbs from outside this trace'})
    );

    expect(screen.getByText('long before trace')).toBeInTheDocument();
    expect(screen.getByText('long after trace')).toBeInTheDocument();
    expect(
      screen.getByText('Showing 2 breadcrumbs from outside this trace.')
    ).toBeInTheDocument();
    expect(
      screen.getByRole('button', {name: 'Hide breadcrumbs from outside this trace'})
    ).toBeInTheDocument();
  });

  it('shows all breadcrumbs when not given trace bounds', () => {
    render(<BreadCrumbs breadcrumbs={breadcrumbs} />);

    for (const message of [
      'long before trace',
      'just before trace',
      'during trace',
      'just after trace',
      'long after trace',
    ]) {
      expect(screen.getByText(message)).toBeInTheDocument();
    }
    expect(screen.queryByText(/from outside this trace/)).not.toBeInTheDocument();
  });

  it('shows breadcrumbs when they have no timestamp', () => {
    render(
      <BreadCrumbs
        breadcrumbs={{values: [makeCrumb('no timestamp')]}}
        traceStart={traceStart}
        traceEnd={traceEnd}
      />
    );

    expect(screen.getByText('no timestamp')).toBeInTheDocument();
    expect(screen.queryByText(/from outside this trace/)).not.toBeInTheDocument();
  });

  it('explains the empty list when every breadcrumb is outside the trace', () => {
    render(
      <BreadCrumbs
        breadcrumbs={{values: [breadcrumbs.values[0]!]}}
        traceStart={traceStart}
        traceEnd={traceEnd}
      />
    );

    expect(screen.getByText('No breadcrumbs during this trace.')).toBeInTheDocument();
    expect(
      screen.getByText('Hiding 1 breadcrumb from outside this trace.')
    ).toBeInTheDocument();
  });
});
