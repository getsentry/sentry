import type * as React from 'react';
import {useEffect} from 'react';
import {useTheme} from '@emotion/react';

import {PictureInPictureProvider} from '@sentry/scraps/pictureInPicture';

import {GlobalStyles} from 'sentry/styles/global';

// Scraps CSS variables resolve from these attributes on <html>.
const ROOT_THEME_ATTRIBUTES = ['data-color-scheme', 'data-theme-dark'];

function syncWindowTheme(pipWindow: Window) {
  const {body, documentElement} = pipWindow.document;
  body.className = document.body.className;
  for (const name of ROOT_THEME_ATTRIBUTES) {
    const value = document.documentElement.getAttribute(name);
    if (value === null) {
      documentElement.removeAttribute(name);
    } else {
      documentElement.setAttribute(name, value);
    }
  }
}

export function SentryPictureInPictureProvider({children}: {children: React.ReactNode}) {
  return (
    <PictureInPictureProvider
      onWindowOpen={syncWindowTheme}
      renderPortalContent={renderPortalContent}
    >
      {children}
    </PictureInPictureProvider>
  );
}

function renderPortalContent(pipWindow: Window) {
  return <PictureInPictureStyles pipWindow={pipWindow} />;
}

function PictureInPictureStyles({pipWindow}: {pipWindow: Window}) {
  const theme = useTheme();

  useEffect(() => {
    syncWindowTheme(pipWindow);
    const observer = new MutationObserver(() => syncWindowTheme(pipWindow));
    observer.observe(document.body, {attributes: true, attributeFilter: ['class']});
    observer.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ROOT_THEME_ATTRIBUTES,
    });
    return () => observer.disconnect();
  }, [pipWindow]);

  return <GlobalStyles theme={theme} />;
}
