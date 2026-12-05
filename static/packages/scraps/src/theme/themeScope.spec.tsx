import {useTheme} from '@emotion/react';
import {render, screen} from '@testing-library/react';

import {ScrapsProvider} from '@sentry/scraps/provider';
import {Tooltip} from '@sentry/scraps/tooltip';

import {ThemeScope} from './index';

function ThemeType({label}: {label: string}) {
  const theme = useTheme();
  return (
    <span data-test-id={label}>{`${theme.type} ${theme.themeDark ?? 'default'}`}</span>
  );
}

function scopeOf(element: HTMLElement) {
  return element.closest('[data-color-scheme]');
}

it('inherits unset values from the parent scope', () => {
  render(
    <ScrapsProvider colorScheme="light" dark="midnight">
      <ThemeScope colorScheme="dark">
        <ThemeType label="dark" />
        <ThemeScope dark="ash">
          <ThemeType label="ash" />
        </ThemeScope>
      </ThemeScope>
    </ScrapsProvider>
  );

  const dark = screen.getByTestId('dark');
  expect(dark).toHaveTextContent('dark midnight');
  expect(scopeOf(dark)).toHaveAttribute('data-color-scheme', 'dark');
  expect(scopeOf(dark)).toHaveAttribute('data-theme-dark', 'midnight');

  const ash = screen.getByTestId('ash');
  expect(ash).toHaveTextContent('dark ash');
  expect(scopeOf(ash)).toHaveAttribute('data-color-scheme', 'dark');
  expect(scopeOf(ash)).toHaveAttribute('data-theme-dark', 'ash');
  expect(scopeOf(ash)).toHaveAttribute('data-theme-light', 'default');
});

it('resets the inherited dark variant when a scope selects the default', () => {
  render(
    <ScrapsProvider colorScheme="dark" dark="midnight">
      <ThemeScope dark="default">
        <ThemeType label="default" />
      </ThemeScope>
    </ScrapsProvider>
  );

  const defaultTheme = screen.getByTestId('default');
  expect(defaultTheme).toHaveTextContent('dark default');
  expect(scopeOf(defaultTheme)).toHaveAttribute('data-theme-dark', 'default');
});

it('follows the operating system for the system scheme', () => {
  const matchMedia = jest
    .fn()
    .mockReturnValue({
      matches: true,
      addEventListener: jest.fn(),
      removeEventListener: jest.fn(),
    });
  const original = window.matchMedia;
  window.matchMedia = matchMedia;
  try {
    render(
      <ThemeScope colorScheme="system">
        <ThemeType label="system" />
      </ThemeScope>
    );
    expect(screen.getByTestId('system')).toHaveTextContent('dark default');
    expect(matchMedia).toHaveBeenCalledWith('(prefers-color-scheme: dark)');
  } finally {
    window.matchMedia = original;
  }
});

it('keeps the scope on content portaled into the body', () => {
  render(
    <ScrapsProvider colorScheme="light">
      <ThemeScope colorScheme="dark">
        <Tooltip title="Scoped tip" forceVisible>
          <button>Trigger</button>
        </Tooltip>
      </ThemeScope>
    </ScrapsProvider>
  );

  const tip = screen.getByText('Scoped tip');
  expect(scopeOf(tip)).not.toBe(document.documentElement);
  expect(scopeOf(tip)).toHaveAttribute('data-color-scheme', 'dark');
});
