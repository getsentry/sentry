import {Fragment, type ReactNode} from 'react';
import {ThemeProvider} from '@emotion/react';
import {useOverlayTriggerState, type OverlayTriggerState} from '@react-stately/overlays';
import {render, screen, waitFor, within} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import {expectTypeOf} from 'expect-type';

import {BottomSheet, type BottomSheetProps} from '@sentry/scraps/bottomSheet';
import {lightTheme} from '@sentry/scraps/theme';

function Wrapper({children}: {children: ReactNode}) {
  return <ThemeProvider theme={lightTheme}>{children}</ThemeProvider>;
}

function Example({
  children,
  onOpenChange,
}: {
  children?: ReactNode;
  onOpenChange?: (isOpen: boolean) => void;
}) {
  const state = useOverlayTriggerState({onOpenChange});

  return (
    <Fragment>
      <button onClick={state.open}>Open details</button>
      <button>Outside action</button>
      <BottomSheet state={state} aria-label="Details">
        {children}
        <button>First action</button>
        <button onClick={state.close}>Close details</button>
      </BottomSheet>
    </Fragment>
  );
}

describe('BottomSheet', () => {
  it('requires exactly one of aria-label or aria-labelledby', () => {
    type Base = {children: ReactNode; state: OverlayTriggerState};

    expectTypeOf<Base>().not.toExtend<BottomSheetProps>();
    expectTypeOf<Base & {'aria-label': string}>().toExtend<BottomSheetProps>();
    expectTypeOf<Base & {'aria-labelledby': string}>().toExtend<BottomSheetProps>();
    expectTypeOf<
      Base & {'aria-label': string; 'aria-labelledby': string}
    >().not.toExtend<BottomSheetProps>();
  });

  it('renders a named modal dialog only when opened', async () => {
    render(<Example />, {wrapper: Wrapper});

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(screen.queryByTestId('bottom-sheet-backdrop')).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Open details'}));

    expect(screen.getByRole('dialog', {name: 'Details'})).toHaveAttribute(
      'aria-modal',
      'true'
    );
  });

  it('uses the referenced heading as the dialog name', () => {
    function NamedSheet() {
      const state = useOverlayTriggerState({defaultOpen: true});
      return (
        <BottomSheet state={state} aria-labelledby="details-heading">
          <h2 id="details-heading">Project details</h2>
        </BottomSheet>
      );
    }
    render(<NamedSheet />, {wrapper: Wrapper});

    expect(screen.getByRole('dialog', {name: 'Project details'})).toBeInTheDocument();
  });

  it('closes on Escape and returns focus to the trigger', async () => {
    const onOpenChange = jest.fn();
    render(<Example onOpenChange={onOpenChange} />, {wrapper: Wrapper});

    const trigger = screen.getByRole('button', {name: 'Open details'});
    await userEvent.click(trigger);
    await userEvent.keyboard('{Escape}');

    expect(onOpenChange.mock.calls).toEqual([[true], [false]]);
    await waitFor(() => expect(trigger).toHaveFocus());
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('closes on a backdrop press', async () => {
    const onOpenChange = jest.fn();
    render(<Example onOpenChange={onOpenChange} />, {wrapper: Wrapper});

    await userEvent.click(screen.getByRole('button', {name: 'Open details'}));
    await userEvent.click(screen.getByTestId('bottom-sheet-backdrop'));

    expect(onOpenChange.mock.calls).toEqual([[true], [false]]);
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  });

  it('focuses the dialog on open and cycles Tab within it', async () => {
    render(<Example />, {wrapper: Wrapper});

    await userEvent.click(screen.getByRole('button', {name: 'Open details'}));

    const dialog = screen.getByRole('dialog', {name: 'Details'});
    const first = within(dialog).getByRole('button', {name: 'First action'});
    const last = within(dialog).getByRole('button', {name: 'Close details'});
    expect(dialog).toHaveFocus();
    await userEvent.tab();
    expect(first).toHaveFocus();
    await userEvent.tab({shift: true});
    expect(last).toHaveFocus();
    await userEvent.tab();
    expect(first).toHaveFocus();
  });

  it('focuses the dialog when opened with the keyboard', async () => {
    render(<Example />, {wrapper: Wrapper});

    await userEvent.tab();
    expect(screen.getByRole('button', {name: 'Open details'})).toHaveFocus();
    await userEvent.keyboard('{Enter}');

    expect(screen.getByRole('dialog', {name: 'Details'})).toHaveFocus();
  });

  it('preserves focus when a child takes focus on mount', async () => {
    render(
      <Example>
        <input aria-label="Search details" ref={input => input?.focus()} />
      </Example>,
      {wrapper: Wrapper}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Open details'}));

    expect(screen.getByRole('textbox', {name: 'Search details'})).toHaveFocus();
  });

  it('closes from the hidden Dismiss buttons for screen readers', async () => {
    const onOpenChange = jest.fn();
    render(<Example onOpenChange={onOpenChange} />, {wrapper: Wrapper});

    await userEvent.click(screen.getByRole('button', {name: 'Open details'}));
    const dialog = screen.getByRole('dialog', {name: 'Details'});
    expect(within(dialog).getAllByRole('button', {name: 'Dismiss'})).toHaveLength(2);
    await userEvent.click(within(dialog).getAllByRole('button', {name: 'Dismiss'})[0]!);

    expect(onOpenChange.mock.calls).toEqual([[true], [false]]);
  });

  it('hides the page from assistive technology while the sheet is open', async () => {
    render(<Example />, {wrapper: Wrapper});

    expect(screen.getByRole('button', {name: 'Outside action'})).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Open details'}));

    expect(
      screen.queryByRole('button', {name: 'Outside action'})
    ).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Close details'}));
    expect(
      await screen.findByRole('button', {name: 'Outside action'})
    ).toBeInTheDocument();
  });
});
