import type * as React from 'react';
import {ThemeProvider} from '@emotion/react';
import {render, screen, waitFor} from '@testing-library/react';
import {userEvent} from '@testing-library/user-event';
import {expectTypeOf} from 'expect-type';

import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {Popover, type PopoverProps} from '@sentry/scraps/popover';
import {lightTheme} from '@sentry/scraps/theme';

function ThemeWrapper({children}: {children: React.ReactNode}) {
  return <ThemeProvider theme={lightTheme}>{children}</ThemeProvider>;
}

describe('Popover', () => {
  it('opens a dialog named by its title', async () => {
    render(
      <Popover
        title="Release health"
        trigger={props => (
          <OverlayTrigger.Button {...props}>Details</OverlayTrigger.Button>
        )}
      >
        Crash free sessions are above target.
      </Popover>,
      {wrapper: ThemeWrapper}
    );

    const trigger = screen.getByRole('button', {name: 'Details'});
    expect(trigger).toHaveAttribute('aria-expanded', 'false');

    await userEvent.click(trigger);

    const dialog = screen.getByRole('dialog', {name: 'Release health'});
    expect(trigger).toHaveAttribute('aria-expanded', 'true');
    expect(trigger).toHaveAttribute('aria-controls', dialog.id);
  });

  it('can be named with aria-label', async () => {
    render(
      <Popover
        aria-label="Release health"
        trigger={props => (
          <OverlayTrigger.Button {...props}>Details</OverlayTrigger.Button>
        )}
      >
        Crash free sessions are above target.
      </Popover>,
      {wrapper: ThemeWrapper}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Details'}));

    expect(screen.getByRole('dialog', {name: 'Release health'})).toBeInTheDocument();
  });

  it('moves focus in on open and back to the trigger on Escape', async () => {
    render(
      <Popover
        title="Release health"
        trigger={props => (
          <OverlayTrigger.Button {...props}>Details</OverlayTrigger.Button>
        )}
      >
        Crash free sessions are above target.
      </Popover>,
      {wrapper: ThemeWrapper}
    );

    const trigger = screen.getByRole('button', {name: 'Details'});
    await userEvent.click(trigger);
    expect(screen.getByRole('dialog', {name: 'Release health'})).toHaveFocus();

    await userEvent.keyboard('{Escape}');

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(trigger).toHaveAttribute('aria-expanded', 'false');
    await waitFor(() => expect(trigger).toHaveFocus());
  });

  it('opens from the keyboard and reaches a link inside with Tab', async () => {
    render(
      <Popover
        title="Release health"
        trigger={props => (
          <OverlayTrigger.Button {...props}>Details</OverlayTrigger.Button>
        )}
      >
        <a href="#release">View release</a>
      </Popover>,
      {wrapper: ThemeWrapper}
    );

    await userEvent.tab();
    expect(screen.getByRole('button', {name: 'Details'})).toHaveFocus();
    await userEvent.keyboard('{Enter}');
    expect(screen.getByRole('dialog', {name: 'Release health'})).toHaveFocus();

    await userEvent.tab();

    expect(screen.getByRole('link', {name: 'View release'})).toHaveFocus();
  });

  it('closes on an outside click', async () => {
    render(
      <div>
        <p>Outside</p>
        <Popover
          title="Release health"
          trigger={props => (
            <OverlayTrigger.Button {...props}>Details</OverlayTrigger.Button>
          )}
        >
          Crash free sessions are above target.
        </Popover>
      </div>,
      {wrapper: ThemeWrapper}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Details'}));
    expect(screen.getByRole('dialog', {name: 'Release health'})).toBeInTheDocument();

    await userEvent.click(screen.getByText('Outside'));

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('closes from a button inside and returns focus to the trigger', async () => {
    render(
      <Popover
        title="Release health"
        trigger={props => (
          <OverlayTrigger.Button {...props}>Details</OverlayTrigger.Button>
        )}
      >
        {({close}) => (
          <button type="button" onClick={close}>
            Done
          </button>
        )}
      </Popover>,
      {wrapper: ThemeWrapper}
    );

    const trigger = screen.getByRole('button', {name: 'Details'});
    await userEvent.click(trigger);
    await userEvent.click(screen.getByRole('button', {name: 'Done'}));

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    await waitFor(() => expect(trigger).toHaveFocus());
  });

  it('requires a title or an aria-label', () => {
    // @ts-expect-error a popover needs an accessible name
    expectTypeOf<{children: string; trigger: () => null}>().toExtend<PopoverProps>();
    expectTypeOf<{
      'aria-label': string;
      children: string;
      title: string;
      trigger: () => null;
      // @ts-expect-error title and aria-label are exclusive
    }>().toExtend<PopoverProps>();
  });
});
