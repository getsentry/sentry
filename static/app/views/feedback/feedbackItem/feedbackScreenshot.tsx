import {useState} from 'react';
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
  ...props
}: ViewerProps & {onOpen?: () => void}) {
  // Attachment MIME types are unreliable. Let the browser try decoding each file.
  const [status, setStatus] = useState<'loading' | 'error' | 'ready'>('loading');
  const [isLong, setIsLong] = useState(false);
  const name = props.attachment.name;

  const preview = (
    <Preview
      {...props}
      fit={isLong ? (onOpen ? 'crop' : 'scroll') : 'contain'}
      onLoad={({currentTarget: {naturalHeight, naturalWidth}}) => {
        setIsLong(naturalHeight / naturalWidth > LONG_ASPECT_RATIO);
        setStatus('ready');
      }}
      onError={() => setStatus('error')}
    />
  );

  return (
    <Frame
      background="secondary"
      borderColor="secondary"
      radius="md"
      overflow={onOpen ? 'hidden' : 'auto'}
      position="relative"
      width="100%"
      minHeight="144px"
      height={onOpen ? undefined : 'calc(100dvh - 176px)'}
    >
      {status === 'error' ? (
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
            <Button size="xs" onClick={() => setStatus('loading')}>
              {t('Retry')}
            </Button>
            <LinkButton size="xs" href={getDownloadUrl(props)} external>
              {t('Download')}
            </LinkButton>
          </Flex>
        </Stack>
      ) : onOpen ? (
        <ImageButton
          variant="link"
          disabled={status === 'loading'}
          aria-label={t('Open screenshot %s', name)}
          onClick={onOpen}
        >
          {preview}
        </ImageButton>
      ) : (
        preview
      )}
      {status === 'loading' && (
        <Flex
          role="status"
          gap="sm"
          align="center"
          justify="center"
          position="absolute"
          inset="0"
          background="secondary"
        >
          <Flex align="center" height="24px">
            <Spinner size={18} />
          </Flex>
          <Text size="sm" variant="muted">
            {t('Loading preview…')}
          </Text>
        </Flex>
      )}
    </Frame>
  );
}

const Frame = styled(Container)`
  aspect-ratio: 16 / 9;
`;

const Preview = styled(ImageViewer)<{fit: 'contain' | 'crop' | 'scroll'}>`
  display: block;
  margin: 0 auto;
  max-width: 100%;
  ${p =>
    p.fit !== 'scroll' &&
    css`
      width: 100%;
      height: 100%;
      object-fit: ${p.fit === 'crop' ? 'cover' : 'scale-down'};
      object-position: ${p.fit === 'crop' ? 'top' : 'center'};
    `}
`;

const ImageButton = styled(Button)`
  width: 100%;
  height: 100%;
  cursor: zoom-in;

  && > [data-button-label] {
    width: 100%;
  }

  /* Frame clips the default focus ring */
  &:focus-visible {
    box-shadow: none;
    outline: 2px solid ${p => p.theme.tokens.focus.default};
    outline-offset: -2px;
  }
`;
