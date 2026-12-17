import {render, screen} from '@testing-library/react';
import {userEvent} from '@testing-library/user-event';

import {ThemeProvider, useTheme} from './themeProvider';

function mockPrefersDark(matches: boolean) {
  window.matchMedia = jest
    .fn()
    .mockReturnValue({
      matches,
      addEventListener: jest.fn(),
      removeEventListener: jest.fn(),
    });
}

function SetTheme() {
  const {setTheme, theme} = useTheme();
  return (
    <button type="button" onClick={() => setTheme('dark')}>
      {theme}
    </button>
  );
}

const original = window.matchMedia;

afterEach(() => {
  window.matchMedia = original;
  localStorage.clear();
});

it('sets the .dark class and data-color-scheme together', async () => {
  mockPrefersDark(false);
  render(
    <ThemeProvider defaultTheme="light">
      <SetTheme />
    </ThemeProvider>
  );

  const root = document.documentElement;
  expect(root).toHaveClass('light');
  expect(root).toHaveAttribute('data-color-scheme', 'light');

  await userEvent.click(screen.getByRole('button'));

  expect(root).toHaveClass('dark');
  expect(root).not.toHaveClass('light');
  expect(root).toHaveAttribute('data-color-scheme', 'dark');
  expect(localStorage.getItem('vite-ui-theme')).toBe('dark');
});

it('resolves the class for the system theme', () => {
  mockPrefersDark(true);
  render(
    <ThemeProvider>
      <SetTheme />
    </ThemeProvider>
  );

  expect(document.documentElement).toHaveClass('dark');
  expect(document.documentElement).toHaveAttribute('data-color-scheme', 'system');
});

it('starts from the stored theme', () => {
  mockPrefersDark(false);
  localStorage.setItem('vite-ui-theme', 'dark');
  render(
    <ThemeProvider defaultTheme="light">
      <SetTheme />
    </ThemeProvider>
  );

  expect(screen.getByRole('button')).toHaveTextContent('dark');
  expect(document.documentElement).toHaveClass('dark');
});
