import type * as React from 'react';
import {ThemeProvider} from '@emotion/react';
import {act, render, screen, waitFor} from '@testing-library/react';
import {userEvent} from '@testing-library/user-event';

import {InfoText} from '@sentry/scraps/info';
import {lightTheme} from '@sentry/scraps/theme';

describe('InfoText', () => {
  function mockOverflow(width: number, containerWidth: number) {
    jest.spyOn(HTMLElement.prototype, 'scrollWidth', 'get').mockReturnValue(width);
    jest
      .spyOn(HTMLElement.prototype, 'clientWidth', 'get')
      .mockReturnValue(containerWidth);
  }

  afterEach(() => {
    jest.restoreAllMocks();
  });

  it('shows the tooltip only when text overflows', async () => {
    mockOverflow(100, 50);

    render(
      <InfoText title="Tooltip content" mode="overflowOnly">
        Text content
      </InfoText>,
      {wrapper: ThemeWrapper}
    );

    const text = screen.getByText('Text content');
    expect(text).toHaveAttribute('tabindex', '0');
    expect(text).toHaveAttribute('aria-describedby');

    await userEvent.hover(text);
    expect(screen.getByText('Tooltip content')).toBeInTheDocument();
  });

  it('does not show the tooltip when text does not overflow', async () => {
    mockOverflow(50, 100);

    render(
      <InfoText title="Tooltip content" mode="overflowOnly">
        Text content
      </InfoText>,
      {wrapper: ThemeWrapper}
    );

    const text = screen.getByText('Text content');
    expect(text).not.toHaveAttribute('tabindex');
    expect(text).not.toHaveAttribute('aria-describedby');

    await userEvent.hover(text);
    expect(screen.queryByText('Tooltip content')).not.toBeInTheDocument();
  });

  it('keeps regular InfoText keyboard interactive', () => {
    render(<InfoText title="Tooltip content">Text content</InfoText>, {
      wrapper: ThemeWrapper,
    });

    expect(screen.getByText('Text content')).toHaveAttribute('tabindex', '0');
  });

  it('tabs through the links before continuing to the next page control', async () => {
    const onFocus = jest.fn();
    render(
      <div>
        <InfoText
          onFocus={onFocus}
          title={
            <div>
              <a href="/plans/">Compare plans</a>
              <a href="/pricing/">Pricing</a>
            </div>
          }
        >
          90 days
        </InfoText>
        <button>Next</button>
      </div>,
      {wrapper: ThemeWrapper}
    );

    await userEvent.tab();
    const trigger = screen.getByText('90 days');
    expect(trigger).toHaveFocus();
    const link = screen.getByRole('link', {name: 'Compare plans'});
    await userEvent.tab();
    expect(link).toHaveFocus();
    await userEvent.tab({shift: true});
    expect(trigger).toHaveFocus();

    await userEvent.tab();
    await userEvent.tab();
    expect(screen.getByRole('link', {name: 'Pricing'})).toHaveFocus();
    await userEvent.tab({shift: true});
    expect(link).toHaveFocus();
    await userEvent.tab();
    onFocus.mockClear();
    await userEvent.tab();
    expect(screen.getByRole('button', {name: 'Next'})).toHaveFocus();
    expect(onFocus).not.toHaveBeenCalled();
    await waitFor(() => expect(link).not.toBeInTheDocument());
  });

  describe('when the trigger is the last control on the page', () => {
    afterEach(() => {
      try {
        jest.runOnlyPendingTimers();
      } finally {
        jest.useRealTimers();
      }
    });

    it('keeps the link focused past the close delay and returns focus on Escape', async () => {
      jest.useFakeTimers();
      const user = userEvent.setup({advanceTimers: jest.advanceTimersByTime});
      render(<InfoText title={<a href="/plans/">Compare plans</a>}>90 days</InfoText>, {
        wrapper: ThemeWrapper,
      });

      await user.tab();
      await user.tab();
      const link = screen.getByRole('link', {name: 'Compare plans'});
      expect(link).toHaveFocus();
      act(() => jest.advanceTimersByTime(1000));
      expect(link).toHaveFocus();

      await user.keyboard('{Escape}');
      act(() => jest.advanceTimersByTime(1000));
      expect(screen.getByText('90 days')).toHaveFocus();
      expect(link).not.toBeInTheDocument();
    });
  });

  it('adds no tab stop for a text-only tooltip', async () => {
    render(
      <div>
        <InfoText title="Retention period">90 days</InfoText>
        <button>Next</button>
      </div>,
      {wrapper: ThemeWrapper}
    );

    await userEvent.tab();
    expect(screen.getByText('Retention period')).toBeInTheDocument();
    await userEvent.tab();
    expect(screen.getByRole('button', {name: 'Next'})).toHaveFocus();
  });

  it('keeps ellipsized text keyboard interactive with the regular tooltip', () => {
    render(
      <InfoText title="Tooltip content" ellipsis>
        Text content
      </InfoText>,
      {wrapper: ThemeWrapper}
    );

    const text = screen.getByText('Text content');
    expect(text).toHaveAttribute('tabindex', '0');
  });
});

function ThemeWrapper({children}: {children: React.ReactNode}) {
  return <ThemeProvider theme={lightTheme}>{children}</ThemeProvider>;
}
