import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {TraceDrawerSection} from './traceDrawerSection';

describe('TraceDrawerSection', () => {
  beforeEach(() => {
    localStorage.clear();
  });

  it('shows content and actions only while open', async () => {
    render(
      <TraceDrawerSection title="Logs" actions={<button>Search</button>}>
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

  it('remembers the collapse state with a storage key', async () => {
    const {unmount} = render(
      <TraceDrawerSection title="Links" storageKey="span-links" initialCollapse>
        link rows
      </TraceDrawerSection>
    );

    await userEvent.click(screen.getByRole('button', {name: 'Links'}));
    expect(screen.getByText('link rows')).toBeInTheDocument();
    unmount();

    render(
      <TraceDrawerSection title="Links" storageKey="span-links" initialCollapse>
        link rows
      </TraceDrawerSection>
    );

    expect(screen.getByText('link rows')).toBeInTheDocument();
  });

  it('forgets the collapse state without a storage key', async () => {
    const {unmount} = render(
      <TraceDrawerSection title="Input">messages</TraceDrawerSection>
    );

    await userEvent.click(screen.getByRole('button', {name: 'Input'}));
    expect(screen.queryByText('messages')).not.toBeInTheDocument();
    unmount();

    render(<TraceDrawerSection title="Input">messages</TraceDrawerSection>);

    expect(screen.getByText('messages')).toBeInTheDocument();
  });
});
