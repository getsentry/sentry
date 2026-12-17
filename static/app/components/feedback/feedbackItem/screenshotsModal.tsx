import {Fragment, useState} from 'react';
import type {Theme} from '@emotion/react';
import {IconDownload} from '@sentry/icons/download';

import {LinkButton} from '@sentry/scraps/button';
import {useHotkeys} from '@sentry/scraps/hotkey';
import {Container, Flex} from '@sentry/scraps/layout';
import type {ModalRenderProps} from '@sentry/scraps/modal';
import {Heading, Text} from '@sentry/scraps/text';

import {ScreenshotPagination} from 'sentry/components/events/eventTagsAndScreenshot/screenshot/screenshotPagination';
import {t} from 'sentry/locale';
import type {EventAttachment} from 'sentry/types/group';
import type {Organization} from 'sentry/types/organization';

import {getDownloadUrl, ScreenshotPreview} from './feedbackScreenshot';

type Props = ModalRenderProps & {
  initialIndex: number;
  organization: Organization;
  projectSlug: string;
  screenshots: EventAttachment[];
};

export function ScreenshotsModal({
  Body,
  CloseButton,
  closeModal,
  initialIndex,
  organization,
  projectSlug,
  screenshots,
}: Props) {
  const [index, setIndex] = useState(initialIndex);
  const screenshot = screenshots[index]!;
  const viewerProps = {
    attachment: screenshot,
    orgSlug: organization.slug,
    projectSlug,
    eventId: screenshot.event_id,
  };
  const previous = () => setIndex(i => (i + screenshots.length - 1) % screenshots.length);
  const next = () => setIndex(i => (i + 1) % screenshots.length);

  useHotkeys([
    {hotkey: 'ArrowLeft', callback: previous},
    {hotkey: 'ArrowRight', callback: next},
  ]);

  return (
    <Fragment>
      <Flex align="center" gap="md" justify="between" minWidth={0} paddingBottom="lg">
        <Heading as="h2" size="lg" ellipsis>
          {screenshot.name}
        </Heading>
        <Flex align="center" gap="md" flexShrink={0}>
          <LinkButton
            size="xs"
            href={getDownloadUrl(viewerProps)}
            external
            icon={<IconDownload />}
            aria-label={t('Download screenshot')}
          />
          <CloseButton onClick={closeModal} />
        </Flex>
      </Flex>
      <Body>
        <ScreenshotPreview key={screenshot.id} {...viewerProps} />
      </Body>
      {screenshots.length > 1 && (
        <Flex justify="center" paddingTop="lg">
          <ScreenshotPagination
            nextDisabled={false}
            previousDisabled={false}
            onNext={next}
            onPrevious={previous}
            headerText={
              <Container padding="0 md">
                <Text size="sm" wrap="nowrap" aria-live="polite">
                  {t('%s of %s', index + 1, screenshots.length)}
                </Text>
              </Container>
            }
          />
        </Flex>
      )}
    </Fragment>
  );
}

export const modalCss = (theme: Theme) => ({
  width: '100%',
  marginTop: '0 !important',
  "[role='document']": {padding: theme.space.lg},
});
