import type * as React from 'react';
import {ThemeProvider} from '@emotion/react';
import {render, screen} from '@testing-library/react';

import {lightTheme} from '@sentry/scraps/theme';

import {Input, type InputProps} from '.';

function ThemeWrapper({children}: {children: React.ReactNode}) {
  return <ThemeProvider theme={lightTheme}>{children}</ThemeProvider>;
}

describe('Input', () => {
  it('maps nativeSize to size', () => {
    render(<Input size="md" nativeSize={5} />, {wrapper: ThemeWrapper});

    expect(screen.getByRole('textbox')).toBeInTheDocument();
    expect(screen.getByRole('textbox')).toHaveAttribute('size', '5');
  });

  it.each<InputProps>([
    {},
    {autoComplete: 'off'},
    {type: 'email'},
    {type: 'search'},
    {type: 'search', autoComplete: 'name'},
  ])('opts out of password managers with %j', props => {
    render(<Input data-test-id="input" {...props} />, {wrapper: ThemeWrapper});

    const input = screen.getByTestId('input');
    expect(input).toHaveAttribute('data-1p-ignore');
    expect(input).toHaveAttribute('data-bwignore');
    expect(input).toHaveAttribute('data-form-type', 'other');
    expect(input).toHaveAttribute('data-lpignore', 'true');
    expect(input).toHaveAttribute('data-protonpass-ignore', 'true');
  });

  it.each<InputProps>([
    {autoComplete: 'name'},
    {type: 'email', autoComplete: 'email'},
    {type: 'password', autoComplete: 'current-password'},
  ])('lets password managers fill the input with %j', props => {
    render(<Input data-test-id="input" {...props} />, {wrapper: ThemeWrapper});

    const input = screen.getByTestId('input');
    expect(input).not.toHaveAttribute('data-1p-ignore');
    expect(input).not.toHaveAttribute('data-bwignore');
    expect(input).not.toHaveAttribute('data-form-type');
    expect(input).not.toHaveAttribute('data-lpignore');
    expect(input).not.toHaveAttribute('data-protonpass-ignore');
  });
});
