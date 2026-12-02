import {ThemeProvider} from '@emotion/react';

import {act, render, renderHook, waitFor} from 'sentry-test/reactTestingLibrary';

import {
  PictureInPicturePortal,
  usePictureInPicture,
} from '@sentry/scraps/pictureInPicture';
import {darkTheme, lightTheme} from '@sentry/scraps/theme';

import {SentryPictureInPictureProvider} from './pictureInPicture';

afterEach(() => {
  delete (window as {documentPictureInPicture?: unknown}).documentPictureInPicture;
  document.body.className = '';
  delete document.documentElement.dataset.colorScheme;
  delete document.documentElement.dataset.themeDark;
});

it('sets app body classes and theme attributes before publishing the window', async () => {
  const pip = {
    document: document.implementation.createHTMLDocument('pip'),
    addEventListener: jest.fn(),
    removeEventListener: jest.fn(),
    close: jest.fn(),
  } as unknown as Window;
  Object.defineProperty(window, 'documentPictureInPicture', {
    configurable: true,
    value: {requestWindow: jest.fn().mockResolvedValue(pip)},
  });
  Object.defineProperty(pip.document, 'defaultView', {value: window});
  document.body.className = 'theme-dark app-body';
  document.documentElement.dataset.colorScheme = 'dark';
  document.documentElement.dataset.themeDark = 'ash';
  const {result} = renderHook(() => usePictureInPicture(), {
    wrapper: SentryPictureInPictureProvider,
  });
  await act(async () => {
    await result.current.requestPipWindow();
  });
  expect(result.current.pipWindow).toBe(pip);
  expect(pip.document.body).toHaveClass('theme-dark', 'app-body');
  expect(pip.document.documentElement).toHaveAttribute('data-color-scheme', 'dark');
  expect(pip.document.documentElement).toHaveAttribute('data-theme-dark', 'ash');
});

it('mirrors theme attribute changes on <html> until unmount', async () => {
  const pip = {document: document.implementation.createHTMLDocument('pip')} as Window;
  Object.defineProperty(pip.document, 'defaultView', {value: window});
  const pipRoot = pip.document.documentElement;
  document.documentElement.dataset.colorScheme = 'light';
  const {unmount} = render(
    <SentryPictureInPictureProvider>
      <PictureInPicturePortal pipWindow={pip}>
        <button type="button">Portal content</button>
      </PictureInPicturePortal>
    </SentryPictureInPictureProvider>
  );
  expect(pipRoot).toHaveAttribute('data-color-scheme', 'light');
  expect(pipRoot).not.toHaveAttribute('data-theme-dark');

  document.documentElement.dataset.colorScheme = 'dark';
  document.documentElement.dataset.themeDark = 'midnight';
  await waitFor(() => expect(pipRoot).toHaveAttribute('data-theme-dark', 'midnight'));
  expect(pipRoot).toHaveAttribute('data-color-scheme', 'dark');

  delete document.documentElement.dataset.themeDark;
  await waitFor(() => expect(pipRoot).not.toHaveAttribute('data-theme-dark'));

  unmount();
  document.documentElement.dataset.colorScheme = 'light';
  await act(async () => {});
  expect(pipRoot).toHaveAttribute('data-color-scheme', 'dark');
});

it('injects app global styles and synchronizes body classes when the theme changes', async () => {
  const pip = {document: document.implementation.createHTMLDocument('pip')} as Window;
  Object.defineProperty(pip.document, 'defaultView', {value: window});
  function Example({theme}: {theme: typeof lightTheme}) {
    return (
      <ThemeProvider theme={theme}>
        <SentryPictureInPictureProvider>
          <PictureInPicturePortal pipWindow={pip}>
            <button type="button">Portal content</button>
          </PictureInPicturePortal>
        </SentryPictureInPictureProvider>
      </ThemeProvider>
    );
  }
  document.body.className = 'theme-light';
  const {rerender, unmount} = render(<Example theme={lightTheme} />);
  expect(pip.document.body).toHaveClass('theme-light');
  expect(
    pip.document.head.querySelector('style[data-emotion="scraps-pip-global"]')
  ).toBeInTheDocument();
  document.body.className = 'theme-dark';
  rerender(<Example theme={darkTheme} />);
  await waitFor(() => expect(pip.document.body).toHaveClass('theme-dark'));
  unmount();
  document.body.className = 'theme-light';
  await act(async () => {});
  expect(pip.document.body).toHaveClass('theme-dark');
  expect(
    pip.document.head.querySelector('style[data-emotion="scraps-pip-global"]')
  ).not.toBeInTheDocument();
});
