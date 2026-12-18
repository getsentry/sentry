import type * as React from 'react';
import {ThemeProvider} from '@emotion/react';
import {render, screen} from '@testing-library/react';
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

    await userEvent.hover(text);
    expect(text).toHaveAccessibleDescription('Tooltip content');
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
          aria-label="Plans"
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
    expect(screen.getByRole('dialog', {name: 'Plans'})).toBeInTheDocument();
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
    expect(link).not.toBeInTheDocument();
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
