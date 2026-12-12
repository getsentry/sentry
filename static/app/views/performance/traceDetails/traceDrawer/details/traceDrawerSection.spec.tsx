import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {trackAnalytics} from 'sentry/utils/analytics';

import {TraceDrawerSection} from './traceDrawerSection';

jest.mock('sentry/utils/analytics');

describe('TraceDrawerSection', () => {
  beforeEach(() => {
    localStorage.clear();
    jest.mocked(trackAnalytics).mockClear();
  });

  it('shows content and actions only while open', async () => {
    render(
      <TraceDrawerSection
        sectionKey="logs"
        title="Logs"
        actions={<button>Search</button>}
      >
        log rows
      </TraceDrawerSection>
    );

    expect(screen.getByRole('region', {name: 'Logs'})).toBeInTheDocument();
    expect(screen.getByText('log rows')).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Search'})).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Logs'}));

    expect(screen.queryByText('log rows')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', {name: 'Search'})).not.toBeInTheDocument();
  });

  it('tracks the state after each toggle', async () => {
    const organization = OrganizationFixture();
    render(
      <TraceDrawerSection sectionKey="logs" title="Logs">
        log rows
      </TraceDrawerSection>,
      {organization}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Logs'}));
    expect(trackAnalytics).toHaveBeenLastCalledWith(
      'trace.trace_drawer_details.section_fold',
      {organization, sectionKey: 'logs', open: false}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Logs'}));
    expect(trackAnalytics).toHaveBeenLastCalledWith(
      'trace.trace_drawer_details.section_fold',
      {organization, sectionKey: 'logs', open: true}
    );
  });

  it('remembers the collapse state when persisted', async () => {
    const {unmount} = render(
      <TraceDrawerSection
        sectionKey="span-links"
        title="Links"
        persistCollapse
        initialCollapse
      >
        link rows
      </TraceDrawerSection>
    );

    await userEvent.click(screen.getByRole('button', {name: 'Links'}));
    expect(screen.getByText('link rows')).toBeInTheDocument();
    unmount();

    render(
      <TraceDrawerSection
        sectionKey="span-links"
        title="Links"
        persistCollapse
        initialCollapse
      >
        link rows
      </TraceDrawerSection>
    );

    expect(screen.getByText('link rows')).toBeInTheDocument();
  });

  it('forgets the collapse state when not persisted', async () => {
    const {unmount} = render(
      <TraceDrawerSection sectionKey="mcp-input" title="Input">
        messages
      </TraceDrawerSection>
    );

    await userEvent.click(screen.getByRole('button', {name: 'Input'}));
    expect(screen.queryByText('messages')).not.toBeInTheDocument();
    unmount();

    render(
      <TraceDrawerSection sectionKey="mcp-input" title="Input">
        messages
      </TraceDrawerSection>
    );

    expect(screen.getByText('messages')).toBeInTheDocument();
  });
});
