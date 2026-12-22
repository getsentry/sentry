import {Fragment, useState} from 'react';
import type {Theme} from '@emotion/react';
import {IconChevron} from '@sentry/icons/chevron';
import {IconClose} from '@sentry/icons/close';
import {IconDownload} from '@sentry/icons/download';

import {Button, LinkButton} from '@sentry/scraps/button';
import {useHotkeys} from '@sentry/scraps/hotkey';
import {Flex} from '@sentry/scraps/layout';
import type {ModalRenderProps} from '@sentry/scraps/modal';
import {Heading, Text} from '@sentry/scraps/text';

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
  Header,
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
  const [zoomed, setZoomed] = useState(false);

  function navigate(offset: number) {
    setIndex((index + offset + screenshots.length) % screenshots.length);
    setZoomed(false);
  }
  const previous = () => navigate(-1);
  const next = () => navigate(1);

  useHotkeys(
    [
      {hotkey: 'ArrowLeft', callback: previous},
      {hotkey: 'ArrowRight', callback: next},
    ],
    // Leave the arrow keys to scrolling while zoomed in.
    {enabled: screenshots.length > 1 && !zoomed}
  );

  return (
    <Fragment>
      <Header aria-label={screenshot.name} />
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
          <Button
            size="xs"
            variant="transparent"
            icon={<IconClose size="xs" />}
            aria-label={t('Close Modal')}
            onClick={closeModal}
          />
        </Flex>
      </Flex>
      <Body>
        <ScreenshotPreview
          key={screenshot.id}
          {...viewerProps}
          onZoomChange={setZoomed}
        />
      </Body>
      {screenshots.length > 1 && (
        <Flex justify="center" align="center" gap="md" paddingTop="lg">
          <Button
            size="xs"
            icon={<IconChevron direction="left" />}
            aria-label={t('Previous')}
            onClick={previous}
          />
          <Text size="sm" wrap="nowrap" tabular aria-live="polite">
            {t('%s of %s', index + 1, screenshots.length)}
          </Text>
          <Button
            size="xs"
            icon={<IconChevron direction="right" />}
            aria-label={t('Next')}
            onClick={next}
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
