import {Fragment, useEffect, useState} from 'react';

import {act, render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {Tooltip} from '@sentry/scraps/tooltip';

import {Hovercard} from './hovercard';

describe('Hovercard', () => {
  beforeEach(() => {
    jest.clearAllMocks();
  });

  it('does not display card before hover', () => {
    render(
      <Hovercard position="top" body="Hovercard Body" header="Hovercard Header">
        Hovercard Trigger
      </Hovercard>
    );

    expect(screen.queryByText(/Hovercard Body/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Hovercard Header/)).not.toBeInTheDocument();
  });

  it('displays the card when hovered', async () => {
    render(
      <Hovercard position="top" body="Hovercard Body" header="Hovercard Header">
        Hovercard Trigger
      </Hovercard>
    );

    await userEvent.hover(screen.getByText('Hovercard Trigger'));

    expect(await screen.findByText(/Hovercard Body/)).toBeInTheDocument();
    expect(await screen.findByText(/Hovercard Header/)).toBeInTheDocument();
  });

  it('becomes a dialog when a link renders after it opens', async () => {
    const {promise, resolve} = Promise.withResolvers<void>();
    function LoadedBody() {
      const [loaded, setLoaded] = useState(false);
      useEffect(() => {
        promise.then(() => setLoaded(true));
      }, []);
      return loaded ? <a href="/issues/">View issues</a> : 'Loading';
    }
    render(
      <Hovercard body={<LoadedBody />}>
        <button>Project</button>
      </Hovercard>
    );

    await userEvent.tab();
    expect(screen.getByRole('tooltip')).toHaveTextContent('Loading');

    await act(() => {
      resolve();
      return promise;
    });

    expect(await screen.findByRole('dialog', {name: 'Project'})).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Project'})).toHaveAttribute(
      'aria-expanded',
      'true'
    );
  });

  it('closes on Escape', async () => {
    render(
      <Hovercard position="top" body="Hovercard Body" header="Hovercard Header">
        Hovercard Trigger
      </Hovercard>
    );

    await userEvent.hover(screen.getByText('Hovercard Trigger'));
    expect(await screen.findByRole('tooltip')).toHaveTextContent('Hovercard Body');

    await userEvent.keyboard('{Escape}');

    await waitFor(() => {
      expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();
    });
  });

  it('always displays card when forceVisible is true', async () => {
    render(
      <Hovercard
        position="top"
        body="Hovercard Body"
        header="Hovercard Header"
        forceVisible
      >
        Hovercard Trigger
      </Hovercard>
    );

    expect(await screen.findByText(/Hovercard Body/)).toBeInTheDocument();
    expect(screen.getByText(/Hovercard Header/)).toBeInTheDocument();
  });

  it('lets Tab leave a forced-open hovercard without looping back to the page controls', async () => {
    render(
      <Fragment>
        <Hovercard forceVisible body={<button>Cancel</button>}>
          <button>Upload</button>
        </Hovercard>
        <button>Save avatar</button>
      </Fragment>
    );

    await userEvent.tab();
    expect(screen.getByRole('button', {name: 'Upload'})).toHaveFocus();
    await userEvent.tab();
    expect(screen.getByRole('button', {name: 'Save avatar'})).toHaveFocus();
    await userEvent.tab();
    expect(screen.getByRole('button', {name: 'Cancel'})).toHaveFocus();
    await userEvent.tab();
    expect(document.body).toHaveFocus();
  });

  it('respects displayTimeout to delay hiding card when hover is removed', async () => {
    const DISPLAY_TIMEOUT = 100;
    render(
      <Hovercard
        position="top"
        body="Hovercard Body"
        header="Hovercard Header"
        displayTimeout={DISPLAY_TIMEOUT}
      >
        Hovercard Trigger
      </Hovercard>
    );

    jest.useFakeTimers();
    await userEvent.hover(screen.getByText('Hovercard Trigger'), {delay: null});
    await userEvent.unhover(screen.getByText('Hovercard Trigger'), {delay: null});

    act(() => jest.advanceTimersByTime(DISPLAY_TIMEOUT - 1));
    jest.useRealTimers();

    expect(screen.getByText(/Hovercard Body/)).toBeInTheDocument();
    expect(screen.getByText(/Hovercard Header/)).toBeInTheDocument();
  });

  it('hides the cards after the display timeout when hover is removed', async () => {
    const DISPLAY_TIMEOUT = 100;
    render(
      <Hovercard
        position="top"
        body="Hovercard Body"
        header="Hovercard Header"
        displayTimeout={DISPLAY_TIMEOUT}
      >
        Hovercard Trigger
      </Hovercard>
    );

    jest.useFakeTimers();
    await userEvent.hover(screen.getByText('Hovercard Trigger'), {delay: null});
    await userEvent.unhover(screen.getByText('Hovercard Trigger'), {delay: null});

    act(() => jest.advanceTimersByTime(DISPLAY_TIMEOUT));
    jest.useRealTimers();

    expect(screen.queryByText(/Hovercard Body/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Hovercard Header/)).not.toBeInTheDocument();
  });

  it('does not snap-close when a tooltip inside the body is hovered', async () => {
    render(
      <Hovercard
        position="top"
        body={
          <Tooltip title="Inner tooltip content">
            <button>Inner trigger</button>
          </Tooltip>
        }
        header="Hovercard Header"
      >
        Hovercard Trigger
      </Hovercard>
    );

    await userEvent.hover(screen.getByText('Hovercard Trigger'));
    expect(await screen.findByText(/Hovercard Header/)).toBeInTheDocument();

    await userEvent.hover(screen.getByText('Inner trigger'));
    expect(screen.getByText(/Hovercard Header/)).toBeInTheDocument();
    expect(await screen.findByText('Inner tooltip content')).toBeInTheDocument();
  });
});
