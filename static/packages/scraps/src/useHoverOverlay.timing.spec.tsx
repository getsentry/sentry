import type * as React from 'react';
import {Fragment, useEffect} from 'react';
import {ThemeProvider} from '@emotion/react';
// Cleanup must run before pending timers drain and real timers are restored.
// oxlint-disable-next-line testing-library/no-manual-cleanup
import {act, cleanup, fireEvent, render, screen} from '@testing-library/react';
import {userEvent} from '@testing-library/user-event';

import {InfoText} from '@sentry/scraps/info';
import {lightTheme} from '@sentry/scraps/theme';
import {HoverOverlayGroupProvider, useHoverOverlay} from '@sentry/scraps/useHoverOverlay';

const OPEN_DELAY = 400;
const CLOSE_DELAY = 150;
const SKIP_DELAY_WINDOW = 600;

function Trigger({
  label,
  onResetReady,
}: {
  label: string;
  onResetReady?: (reset: () => void) => void;
}) {
  const {wrapTrigger, isOpen, snapClosed, overlayProps, reset} = useHoverOverlay({
    skipWrapper: true,
  });

  useEffect(() => {
    onResetReady?.(reset);
  }, [onResetReady, reset]);

  return (
    <Fragment>
      {wrapTrigger(<button type="button">{label}</button>)}
      {isOpen && !snapClosed && (
        <div
          role="tooltip"
          aria-label={label}
          onMouseEnter={overlayProps.onMouseEnter}
          onMouseLeave={overlayProps.onMouseLeave}
        >
          Overlay
        </div>
      )}
    </Fragment>
  );
}

function DelayedForceVisibleTrigger({
  forceVisible,
}: {
  forceVisible?: boolean | 'delayed';
}) {
  const {wrapTrigger, isOpen} = useHoverOverlay({skipWrapper: true, forceVisible});

  return (
    <Fragment>
      {wrapTrigger(<button type="button">Delayed force visible</button>)}
      {isOpen && <div role="tooltip">Overlay</div>}
    </Fragment>
  );
}

describe('useHoverOverlay timing', () => {
  const originalNodeEnv = process.env.NODE_ENV;

  beforeEach(() => {
    process.env.NODE_ENV = 'production';
    jest.useFakeTimers();
  });

  afterEach(() => {
    try {
      cleanup();
      act(() => {
        jest.runOnlyPendingTimers();
      });
    } finally {
      jest.useRealTimers();
      process.env.NODE_ENV = originalNodeEnv;
      jest.restoreAllMocks();
    }
  });

  // Each render is scoped to its own <HoverOverlayGroupProvider>, so group
  // state (warmth, snap-close listeners, pending cool-down timers) is
  // isolated per test without reaching into module internals.
  function renderInGroup(ui: React.ReactElement) {
    return render(ui, {
      wrapper: ({children}) => (
        <ThemeWrapper>
          <HoverOverlayGroupProvider>{children}</HoverOverlayGroupProvider>
        </ThemeWrapper>
      ),
    });
  }

  function hover(el: HTMLElement) {
    fireEvent.pointerEnter(el);
  }
  function unhover(el: HTMLElement) {
    fireEvent.pointerLeave(el);
  }
  function advance(ms: number) {
    act(() => {
      jest.advanceTimersByTime(ms);
    });
  }

  it('lets Tab reach the link without waiting for the hover delay', async () => {
    const user = userEvent.setup({advanceTimers: jest.advanceTimersByTime});
    renderInGroup(
      <Fragment>
        <InfoText title={<a href="/plans/">Compare plans</a>}>90 days</InfoText>
        <button>Next</button>
      </Fragment>
    );

    await user.tab();
    await user.tab();
    expect(screen.getByRole('link', {name: 'Compare plans'})).toHaveFocus();
  });

  it('keeps the last link focused past the close delay and restores focus on Escape', async () => {
    const user = userEvent.setup({advanceTimers: jest.advanceTimersByTime});
    renderInGroup(
      <InfoText title={<a href="/plans/">Compare plans</a>}>90 days</InfoText>
    );

    await user.tab();
    await user.tab();
    const link = screen.getByRole('link', {name: 'Compare plans'});
    expect(link).toHaveFocus();
    advance(CLOSE_DELAY);
    expect(link).toHaveFocus();

    await user.keyboard('{Escape}');
    advance(OPEN_DELAY);
    expect(screen.getByText('90 days')).toHaveFocus();
    expect(link).not.toBeInTheDocument();
  });

  it('keeps the overlay open when the pointer leaves a keyboard-focused trigger', async () => {
    const user = userEvent.setup({advanceTimers: jest.advanceTimersByTime});
    renderInGroup(<Trigger label="Details" />);
    const trigger = screen.getByRole('button', {name: 'Details'});

    await user.tab();
    advance(OPEN_DELAY);
    hover(trigger);
    unhover(trigger);
    advance(CLOSE_DELAY);
    expect(screen.getByRole('tooltip')).toBeInTheDocument();

    await user.tab();
    advance(CLOSE_DELAY);
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();
  });

  it('waits OPEN_DELAY before opening on a cold hover', () => {
    renderInGroup(<Trigger label="a" />);

    hover(screen.getByRole('button', {name: 'a'}));

    advance(OPEN_DELAY - 1);
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();

    advance(1);
    expect(screen.getByRole('tooltip')).toBeInTheDocument();
  });

  it('stays warm for SKIP_DELAY_WINDOW after a tooltip closes — neighbor opens instantly', () => {
    renderInGroup(
      <Fragment>
        <Trigger label="a" />
        <Trigger label="b" />
      </Fragment>
    );

    const a = screen.getByRole('button', {name: 'a'});
    const b = screen.getByRole('button', {name: 'b'});

    hover(a);
    advance(OPEN_DELAY);
    expect(screen.getByRole('tooltip')).toBeInTheDocument();

    unhover(a);
    advance(CLOSE_DELAY);
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();

    advance(SKIP_DELAY_WINDOW - 1);

    hover(b);
    expect(screen.getByRole('tooltip')).toBeInTheDocument();
  });

  it('restores the hover delay after the active trigger unmounts', async () => {
    const user = userEvent.setup({advanceTimers: jest.advanceTimersByTime});
    const {rerender} = renderInGroup(
      <Fragment>
        <Trigger label="a" />
        <Trigger key="b" label="b" />
      </Fragment>
    );
    await user.tab();
    expect(screen.getByRole('tooltip', {name: 'a'})).toBeInTheDocument();

    rerender(<Trigger key="b" label="b" />);
    advance(SKIP_DELAY_WINDOW);
    hover(screen.getByRole('button', {name: 'b'}));
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();
    advance(OPEN_DELAY);
    expect(screen.getByRole('tooltip', {name: 'b'})).toBeInTheDocument();
  });

  it('goes cold after SKIP_DELAY_WINDOW with no new hover', () => {
    renderInGroup(
      <Fragment>
        <Trigger label="a" />
        <Trigger label="b" />
      </Fragment>
    );

    const a = screen.getByRole('button', {name: 'a'});
    const b = screen.getByRole('button', {name: 'b'});

    hover(a);
    advance(OPEN_DELAY);
    unhover(a);

    advance(CLOSE_DELAY);
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();

    advance(SKIP_DELAY_WINDOW + 1);

    hover(b);
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();

    advance(OPEN_DELAY);
    expect(screen.getByRole('tooltip')).toBeInTheDocument();
  });

  it('cancels a pending open when the user leaves during warmup', () => {
    renderInGroup(<Trigger label="a" />);
    const a = screen.getByRole('button', {name: 'a'});

    hover(a);
    advance(OPEN_DELAY - 10);
    unhover(a);

    advance(100);
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();

    // Group never warmed (we never actually opened) — a fresh hover should
    // still pay the full warmup delay.
    hover(a);
    advance(OPEN_DELAY - 1);
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();
    advance(1);
    expect(screen.getByRole('tooltip')).toBeInTheDocument();
  });

  it('holds an overlay open for CLOSE_DELAY after trigger unhover', () => {
    renderInGroup(<Trigger label="a" />);
    const a = screen.getByRole('button', {name: 'a'});

    hover(a);
    advance(OPEN_DELAY);
    expect(screen.getByRole('tooltip')).toBeInTheDocument();

    unhover(a);
    advance(CLOSE_DELAY - 1);
    expect(screen.getByRole('tooltip')).toBeInTheDocument();

    advance(1);
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();
  });

  it('moving from the trigger to the overlay keeps it open', () => {
    renderInGroup(<Trigger label="a" />);
    const a = screen.getByRole('button', {name: 'a'});

    hover(a);
    advance(OPEN_DELAY);

    unhover(a);
    advance(CLOSE_DELAY - 10);
    const tooltip = screen.getByRole('tooltip');

    fireEvent.mouseEnter(tooltip);
    advance(CLOSE_DELAY);
    expect(screen.getByRole('tooltip')).toBeInTheDocument();

    fireEvent.mouseLeave(tooltip);
    advance(CLOSE_DELAY);
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();
  });

  it('reset() while open starts the group cooldown so neighbors open instantly', () => {
    let aReset: (() => void) | undefined;
    renderInGroup(
      <Fragment>
        <Trigger label="a" onResetReady={fn => (aReset = fn)} />
        <Trigger label="b" />
      </Fragment>
    );
    const a = screen.getByRole('button', {name: 'a'});
    const b = screen.getByRole('button', {name: 'b'});

    hover(a);
    advance(OPEN_DELAY);
    expect(screen.getByRole('tooltip')).toBeInTheDocument();

    act(() => aReset?.());
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();

    hover(b);
    expect(screen.getByRole('tooltip')).toBeInTheDocument();
  });

  it('reset() during warmup cancels the pending open and leaves the group cold', () => {
    let aReset: (() => void) | undefined;
    renderInGroup(
      <Fragment>
        <Trigger label="a" onResetReady={fn => (aReset = fn)} />
        <Trigger label="b" />
      </Fragment>
    );
    const a = screen.getByRole('button', {name: 'a'});
    const b = screen.getByRole('button', {name: 'b'});

    hover(a);
    advance(OPEN_DELAY - 100);
    act(() => aReset?.());
    advance(OPEN_DELAY);
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();

    // Since 'a' never actually opened, 'b' starts cold.
    hover(b);
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();
    advance(OPEN_DELAY);
    expect(screen.getByRole('tooltip')).toBeInTheDocument();
  });

  it('snap-closes a sibling that is still in its cooling window', () => {
    renderInGroup(
      <Fragment>
        <Trigger label="a" />
        <Trigger label="b" />
      </Fragment>
    );
    const a = screen.getByRole('button', {name: 'a'});
    const b = screen.getByRole('button', {name: 'b'});

    hover(a);
    advance(OPEN_DELAY);

    // Unhover puts A in cooling, not idle.
    unhover(a);
    expect(screen.getByRole('tooltip', {name: 'a'})).toBeInTheDocument();

    hover(b);
    // A snaps even though it was mid-cooling (still visible).
    expect(screen.queryByRole('tooltip', {name: 'a'})).not.toBeInTheDocument();
    expect(screen.getByRole('tooltip', {name: 'b'})).toBeInTheDocument();
  });

  it("does not let a snap-closed cooling overlay's hide timer cool the group", () => {
    renderInGroup(
      <Fragment>
        <Trigger label="a" />
        <Trigger label="b" />
        <Trigger label="c" />
      </Fragment>
    );
    const a = screen.getByRole('button', {name: 'a'});
    const b = screen.getByRole('button', {name: 'b'});
    const c = screen.getByRole('button', {name: 'c'});

    hover(a);
    advance(OPEN_DELAY);
    unhover(a); // A goes cooling with a pending hide timer.

    hover(b); // Snaps A; the stale hide timer must be cancelled.
    expect(screen.getByRole('tooltip', {name: 'b'})).toBeInTheDocument();

    // Advance past where A's hide timer would have fired and past where the
    // resulting stale cooldown would have expired. If the timer weren't
    // cancelled, the group would go cold here while B is still open.
    advance(CLOSE_DELAY + SKIP_DELAY_WINDOW + 10);

    // Move to C via an unhover-then-hover cycle within the warm window.
    unhover(b);
    hover(c);
    expect(screen.getByRole('tooltip')).toBeInTheDocument();
  });

  it('does not snap the overlay that is itself opening', () => {
    renderInGroup(<Trigger label="a" />);
    const a = screen.getByRole('button', {name: 'a'});

    hover(a);
    advance(OPEN_DELAY);
    expect(screen.getByRole('tooltip', {name: 'a'})).toBeInTheDocument();
  });

  it('resets snap when the snapped overlay is re-hovered', () => {
    renderInGroup(
      <Fragment>
        <Trigger label="a" />
        <Trigger label="b" />
      </Fragment>
    );
    const a = screen.getByRole('button', {name: 'a'});
    const b = screen.getByRole('button', {name: 'b'});

    hover(a);
    advance(OPEN_DELAY);
    unhover(a);
    hover(b);
    expect(screen.getByRole('tooltip')).toBeInTheDocument();

    // User moves back to A within the warm window — A should open again and
    // clear its snap flag.
    unhover(b);
    hover(a);
    expect(screen.getByRole('tooltip', {name: 'a'})).toBeInTheDocument();
  });

  it('honors delay=0 even when the group is cold', () => {
    function ZeroDelayTrigger({label}: {label: string}) {
      const {wrapTrigger, isOpen} = useHoverOverlay({skipWrapper: true, delay: 0});
      return (
        <Fragment>
          {wrapTrigger(<button type="button">{label}</button>)}
          {isOpen && <div role="tooltip">Overlay</div>}
        </Fragment>
      );
    }
    renderInGroup(<ZeroDelayTrigger label="a" />);

    hover(screen.getByRole('button', {name: 'a'}));
    expect(screen.getByRole('tooltip')).toBeInTheDocument();
  });

  it('honors the open delay for delayed force visibility', () => {
    renderInGroup(<DelayedForceVisibleTrigger forceVisible="delayed" />);

    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();

    advance(OPEN_DELAY - 1);
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();

    advance(1);
    expect(screen.getByRole('tooltip')).toBeInTheDocument();
  });
});

function ThemeWrapper({children}: {children: React.ReactNode}) {
  return <ThemeProvider theme={lightTheme}>{children}</ThemeProvider>;
}
