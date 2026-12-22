import {useLayoutEffect, useRef, useState, type MouseEvent} from 'react';
import {css} from '@emotion/react';
import styled from '@emotion/styled';
import {IconEllipsis} from '@sentry/icons/ellipsis';

import {Button, LinkButton} from '@sentry/scraps/button';
import {DropdownMenu} from '@sentry/scraps/dropdownMenu';
import {InfoText} from '@sentry/scraps/info';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {RevealOnHover} from '@sentry/scraps/revealOnHover';
import {Spinner} from '@sentry/scraps/spinner';
import {Text} from '@sentry/scraps/text';

import {ImageViewer} from 'sentry/components/events/attachmentViewers/imageViewer';
import {
  getAttachmentUrl,
  type ViewerProps,
} from 'sentry/components/events/attachmentViewers/utils';
import {t} from 'sentry/locale';
import {resolveHostname} from 'sentry/utils/api/resolveHostname';
import {useDimensions} from 'sentry/utils/useDimensions';

import {DelayedLoading} from './delayedLoading';

// Taller than any phone screen, so likely a full page capture. Fitting one of
// these to the available height shrinks it to an unreadable sliver.
const LONG_ASPECT_RATIO = 3;

export function getDownloadUrl(props: ViewerProps) {
  return resolveHostname(`/api/0${getAttachmentUrl(props)}?download=1`);
}

type Props = ViewerProps & {onOpen: () => void; onDelete?: () => void};

export function FeedbackScreenshot({onOpen, onDelete, ...props}: Props) {
  const [menuOpen, setMenuOpen] = useState(false);

  return (
    <RevealOnHover position="relative" role="listitem" minWidth={0}>
      <ScreenshotPreview {...props} onOpen={onOpen} />
      <Container position="absolute" top="0" right="0" padding="sm">
        <RevealOnHover.Action visible={menuOpen}>
          <DropdownMenu
            position="bottom-end"
            onOpenChange={setMenuOpen}
            trigger={triggerProps => (
              <OverlayTrigger.IconButton
                {...triggerProps}
                aria-label={t('Actions for %s', props.attachment.name)}
                icon={<IconEllipsis />}
                size="xs"
              />
            )}
            items={[
              {
                key: 'download',
                label: t('Download'),
                externalHref: getDownloadUrl(props),
              },
              {
                key: 'delete',
                label: t('Delete screenshot'),
                hidden: !onDelete,
                priority: 'danger',
                onAction: onDelete,
              },
            ]}
          />
        </RevealOnHover.Action>
      </Container>
    </RevealOnHover>
  );
}

export function ScreenshotPreview({
  onOpen,
  onZoomChange,
  ...props
}: ViewerProps & {onOpen?: () => void; onZoomChange?: (zoomed: boolean) => void}) {
  // Attachment MIME types are unreliable. Let the browser try decoding each file.
  const [image, setImage] = useState<
    'loading' | 'error' | {height: number; width: number}
  >('loading');
  const {ref, width, height} = useDimensions();
  const ready = typeof image === 'object';
  const isLong = ready && image.height / image.width > LONG_ASPECT_RATIO;
  const canZoom = ready && (image.width > width || (!isLong && image.height > height));
  const [zoom, setZoom] = useState<{x: number; y: number} | null>(null);
  const viewport = useRef<HTMLDivElement>(null);
  const name = props.attachment.name;

  useLayoutEffect(() => {
    const frame = viewport.current;
    // Keep the clicked detail in view after switching to the original dimensions.
    if (zoom && frame) {
      frame.scrollLeft = zoom.x * frame.scrollWidth - frame.clientWidth / 2;
      frame.scrollTop = zoom.y * frame.scrollHeight - frame.clientHeight / 2;
    }
  }, [zoom]);

  function toggleZoom(event: MouseEvent<HTMLButtonElement>) {
    onZoomChange?.(!zoom);
    if (zoom) {
      setZoom(null);
    } else if (event.target instanceof HTMLImageElement) {
      const rect = event.target.getBoundingClientRect();
      setZoom({
        x: (event.clientX - rect.left) / rect.width,
        y: (event.clientY - rect.top) / rect.height,
      });
    } else {
      // Keyboard activation or a click in the space around the image.
      setZoom({x: 0.5, y: 0.5});
    }
  }

  const display: Display = zoom
    ? 'actual'
    : isLong
      ? onOpen
        ? 'crop'
        : 'scroll'
      : 'fit';
  const zoomLabel = zoom ? t('Fit to window') : t('View actual size');

  return (
    <Container
      ref={onOpen ? undefined : ref}
      position="relative"
      width="100%"
      minWidth={0}
    >
      <Frame
        ref={viewport}
        background="secondary"
        borderColor="secondary"
        radius="md"
        overflow={zoom || (isLong && !onOpen) ? 'auto' : 'hidden'}
        position="relative"
        width="100%"
        minHeight="144px"
        height={onOpen ? undefined : 'calc(100dvh - 176px)'}
      >
        {image === 'error' ? (
          <Stack
            align="center"
            justify="center"
            gap="md"
            padding="md"
            position="absolute"
            inset="0"
          >
            <Text size="sm" bold>
              {t('Preview unavailable')}
            </Text>
            <Container maxWidth="100%">
              <InfoText mode="overflowOnly" title={name} size="sm" variant="muted">
                {name}
              </InfoText>
            </Container>
            <Flex gap="sm" wrap="wrap" justify="center">
              <Button size="xs" onClick={() => setImage('loading')}>
                {t('Retry')}
              </Button>
              <LinkButton size="xs" href={getDownloadUrl(props)} external>
                {t('Download')}
              </LinkButton>
            </Flex>
          </Stack>
        ) : (
          <ImageButton
            type="button"
            disabled={!ready || (!onOpen && !canZoom && !zoom)}
            aria-label={
              onOpen ? t('Open screenshot %s', name) : canZoom || zoom ? zoomLabel : name
            }
            onClick={onOpen ?? toggleZoom}
            display={display}
          >
            <Preview
              {...props}
              display={display}
              naturalWidth={ready ? image.width : undefined}
              onLoad={({currentTarget}) =>
                setImage({
                  width: currentTarget.naturalWidth,
                  height: currentTarget.naturalHeight,
                })
              }
              onError={() => setImage('error')}
            />
          </ImageButton>
        )}
        {image === 'loading' && (
          <Flex
            role="status"
            gap="sm"
            align="center"
            justify="center"
            position="absolute"
            inset="0"
            background="secondary"
          >
            <DelayedLoading>
              <Flex align="center" height="24px">
                <Spinner size={18} />
              </Flex>
              <Text size="sm" variant="muted">
                {t('Loading preview…')}
              </Text>
            </DelayedLoading>
          </Flex>
        )}
      </Frame>
    </Container>
  );
}

const Frame = styled(Container)`
  aspect-ratio: 16 / 9;
`;

/**
 * - fit: the whole image, scaled down to the frame
 * - crop: the top of a long image, for thumbnails
 * - scroll: a long image scaled to the frame's width
 * - actual: original dimensions
 */
type Display = 'fit' | 'crop' | 'scroll' | 'actual';

const Preview = styled(ImageViewer, {
  shouldForwardProp: prop => prop !== 'display' && prop !== 'naturalWidth',
})<{display: Display; naturalWidth?: number}>`
  && {
    max-width: ${p => (p.display === 'actual' ? 'none' : '100%')};
    max-height: ${p => (p.display === 'fit' ? '100%' : 'none')};
    ${p =>
      p.display === 'crop' &&
      css`
        width: ${p.naturalWidth}px;
        height: 100%;
        object-fit: cover;
        object-position: top;
      `}
  }
`;

const ImageButton = styled('button', {shouldForwardProp: prop => prop !== 'display'})<{
  display: Display;
}>`
  display: block;
  text-align: center;
  width: ${p => (p.display === 'actual' ? 'max-content' : '100%')};
  height: ${p =>
    p.display === 'actual' || p.display === 'scroll' ? 'max-content' : '100%'};
  min-width: 100%;
  min-height: 100%;
  padding: 0;
  border: 0;
  background: transparent;
  line-height: 0;
  cursor: ${p => (p.display === 'actual' ? 'zoom-out' : 'zoom-in')};
  &:disabled {
    cursor: default;
  }
  &:focus-visible {
    outline: 2px solid ${p => p.theme.tokens.focus.default};
    outline-offset: -2px;
  }
`;
