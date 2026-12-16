import {Fragment} from 'react';

import tracingKeyboardShortcuts from 'sentry-images/spot/tracing-keyboard-shortcuts.svg';

import {Image} from '@sentry/scraps/image';
import {Grid, Stack} from '@sentry/scraps/layout';
import {type ModalRenderProps} from '@sentry/scraps/modal/store';
import {Heading, Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';

const KEYBOARD_SHORTCUTS: Array<[string, string]> = [
  ['\u2191 / \u2193', t('Navigate up or down')],
  ['\u2190 / \u2192', t('Collapse or expand')],
  [t('Shift') + ' + \u2191 / \u2193', t('Jump to first/last element')],
];

const TIMELINE_SHORTCUTS: Array<[string, string]> = [
  [t('Cmd / Ctrl + Scroll'), t('Zoom in/out at cursor')],
  [t('Shift + Scroll'), t('Scroll horizontally')],
  [t('Double click'), t('Zoom to fill')],
];

export function TraceShortcutsModal({Header, Body}: ModalRenderProps) {
  return (
    <Fragment>
      <Header closeButton>
        <Heading as="h4">{t('Shortcuts')}</Heading>
      </Header>
      <Body>
        <Grid columns="1fr 38%" gap="xl">
          <Stack as="ul" margin="0" padding="0">
            {[...KEYBOARD_SHORTCUTS, ...TIMELINE_SHORTCUTS].map(([key, description]) => (
              <Grid
                as="li"
                key={key}
                columns="minmax(130px, min-content) 1fr"
                height="28px"
              >
                <Text bold size="sm" variant="accent">
                  {key}
                </Text>
                <Text size="sm">{description}</Text>
              </Grid>
            ))}
          </Stack>
          <Image
            src={tracingKeyboardShortcuts}
            alt={t('Sentry cant fix this')}
            height="100%"
            loading="eager"
            objectFit="cover"
          />
        </Grid>
      </Body>
    </Fragment>
  );
}
