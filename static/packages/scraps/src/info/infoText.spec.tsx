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
