import {useEffect, useEffectEvent, useRef, useState} from 'react';
import {css, useTheme} from '@emotion/react';

import {Alert} from '@sentry/scraps/alert';
import {Button} from '@sentry/scraps/button';
import {Container, Stack} from '@sentry/scraps/layout';

import {t} from 'sentry/locale';

import {loadRecaptcha} from './loadRecaptcha';

interface Props {
  onRetry: () => void;
  onToken: (token: string | null) => void;
  siteKey: string;
}

export function RecaptchaV2Challenge({onRetry, onToken, siteKey}: Props) {
  const {type: theme} = useTheme();
  const container = useRef<HTMLDivElement>(null);
  const previousTheme = useRef(theme);
  const [hasError, setHasError] = useState(false);
  const updateToken = useEffectEvent(onToken);

  useEffect(() => {
    const element = container.current;
    if (!element) {
      return;
    }

    /**
     * Google sets the theme when creating the widget. A replacement widget needs
     * its own response, so clear the previous token when the theme changes.
     */
    if (previousTheme.current !== theme) {
      previousTheme.current = theme;
      updateToken(null);
    }

    const controller = new AbortController();
    function handleToken(token: string | null) {
      if (!controller.signal.aborted) {
        updateToken(token);
      }
    }

    function reportError() {
      if (!controller.signal.aborted) {
        updateToken(null);
        setHasError(true);
      }
    }

    loadRecaptcha()
      .then(api => {
        if (controller.signal.aborted) {
          return;
        }

        setHasError(false);
        api.render(element, {
          sitekey: siteKey,
          theme,
          callback: handleToken,
          'expired-callback': () => handleToken(null),
          'error-callback': reportError,
        });
      })
      .catch(reportError);

    return () => {
      controller.abort();
      element.replaceChildren();
    };
  }, [siteKey, theme]);

  return (
    <Stack gap="sm">
      <Container key={theme} ref={container} hidden={hasError} css={widgetColorScheme} />
      {hasError && (
        <Alert
          role="alert"
          variant="danger"
          trailingItems={
            <Button size="xs" onClick={onRetry}>
              {t('Retry')}
            </Button>
          }
        >
          {t('Could not load the reCAPTCHA challenge.')}
        </Alert>
      )}
    </Stack>
  );
}

/**
 * Match Google's document color scheme so the browser keeps the frame canvas
 * transparent. The widget's theme is set separately in render.
 */
const widgetColorScheme = css`
  color-scheme: light;
`;
