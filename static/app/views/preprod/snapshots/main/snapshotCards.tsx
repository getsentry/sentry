import {memo, useCallback, useState} from 'react';
import {ThemeProvider} from '@emotion/react';
import styled from '@emotion/styled';
import {IconFile} from '@sentry/icons/file';
import {IconInfo} from '@sentry/icons/info';
import {IconLink} from '@sentry/icons/link';
import {IconMoon} from '@sentry/icons/moon';
import {IconSun} from '@sentry/icons/sun';
import {IconWarning} from '@sentry/icons/warning';
import {useStore} from 'zustand';

import {Alert} from '@sentry/scraps/alert';
import {Tag} from '@sentry/scraps/badge';
import {Button} from '@sentry/scraps/button';
import {CodeBlock} from '@sentry/scraps/codeBlock';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';
import type {ContentVariant} from '@sentry/scraps/theme';
import {darkTheme, lightTheme} from '@sentry/scraps/theme';
import {Tooltip} from '@sentry/scraps/tooltip';

import {t} from 'sentry/locale';
import {ConfigStore} from 'sentry/stores/configStore';
import {formatPercentage} from 'sentry/utils/number/formatPercentage';
import {useCopyToClipboard} from 'sentry/utils/useCopyToClipboard';
import type {
  SnapshotDiffPair,
  SnapshotImage,
} from 'sentry/views/preprod/types/snapshotTypes';
import {
  DiffStatus,
  getImageName,
  getSnapshotImageUrl,
} from 'sentry/views/preprod/types/snapshotTypes';

import type {DiffMode} from './imageDisplay/diffImageDisplay';
import {CollapsibleBadgeRow} from './collapsibleBadgeRow';
import {
  ImageColumn,
  OnionCardBody,
  SplitPairBody,
  WipeCardBody,
} from './snapshotDiffBodies';
import {SnapshotCanvasWrapper, SnapshotVariantFrame} from './snapshotFrames';
import {ViewedCheckbox} from './viewedCheckbox';

function useSiteIsDark(): boolean {
  return useStore(ConfigStore, state => state.theme === 'dark');
}

export function DarkAware({
  isDark,
  children,
}: {
  children: React.ReactNode;
  isDark: boolean;
}) {
  // `isDark` is an absolute target: only impose a theme when it differs from the
  // site theme, otherwise inherit the ambient one.
  const siteIsDark = useSiteIsDark();
  if (isDark === siteIsDark) {
    return children;
  }
  return (
    <ThemeProvider theme={isDark ? darkTheme : lightTheme}>{children}</ThemeProvider>
  );
}

type CanvasTheme = 'light' | 'dark' | 'auto';

// Canvas (dark/light) for a snapshot image: its canvas_theme, else the site
// theme; user-toggleable. With resyncKey set, navigating to a themed image
// adopts its canvas while a themeless one keeps the current (so a toggle sticks).
export function useCanvasTheme(
  imageTheme: SnapshotImage['canvas_theme'],
  resyncKey?: string
): {isDark: boolean; toggleIsDark: () => void} {
  const siteIsDark = useSiteIsDark();
  const [canvasTheme, setCanvasTheme] = useState<CanvasTheme>(() => imageTheme ?? 'auto');

  const [lastKey, setLastKey] = useState(resyncKey);
  if (resyncKey !== lastKey) {
    setLastKey(resyncKey);
    if (imageTheme) {
      setCanvasTheme(imageTheme);
    }
  }

  const isDark = canvasTheme === 'auto' ? siteIsDark : canvasTheme === 'dark';
  const toggleIsDark = useCallback(
    () => setCanvasTheme(isDark ? 'light' : 'dark'),
    [isDark]
  );

  return {isDark, toggleIsDark};
}

export function ErroredBanner() {
  return (
    <Container padding="0 xl md">
      <Alert variant="danger" showIcon>
        {t(
          'Unknown error: failed to compare these images (base and head images still shown below).'
        )}
      </Alert>
    </Container>
  );
}

export const PairCard = memo(function PairCardImpl({
  pair,
  imageBaseUrl,
  headBranch,
  isSelected,
  copyUrl,
  diffMode,
  overlayColor,
  overlayOpacity,
  diffImageBaseUrl,
  snapshotKey,
  status = DiffStatus.CHANGED,
  onSelectSnapshot,
  onOpenSnapshot,
  onCopyLink,
  onCopyMetadata,
  isViewed = false,
  onToggleViewed,
}: {
  copyUrl: string;
  diffMode: DiffMode;
  imageBaseUrl: string;
  isSelected: boolean;
  pair: SnapshotDiffPair;
  snapshotKey: string;
  diffImageBaseUrl?: string;
  headBranch?: string | null;
  isViewed?: boolean;
  onCopyLink?: () => void;
  onCopyMetadata?: () => void;
  onOpenSnapshot?: (key: string) => void;
  onSelectSnapshot?: (key: string | null) => void;
  onToggleViewed?: () => void;
  overlayColor?: string;
  overlayOpacity?: number;
  status?: DiffStatus;
}) {
  const {isDark, toggleIsDark} = useCanvasTheme(pair.head_image.canvas_theme);
  const image = pair.head_image;
  const baseUrl = getSnapshotImageUrl(imageBaseUrl, pair.base_image);
  const headUrl = getSnapshotImageUrl(imageBaseUrl, image);

  const handleSelect = onSelectSnapshot
    ? (e: React.MouseEvent) => {
        e.stopPropagation();
        onSelectSnapshot(isSelected ? null : snapshotKey);
      }
    : undefined;
  const handleOpen = onOpenSnapshot ? () => onOpenSnapshot(snapshotKey) : undefined;

  const effectiveDiffMode = status === DiffStatus.ERRORED ? 'split' : diffMode;

  let body: React.ReactNode;
  if (effectiveDiffMode === 'split') {
    body = (
      <SnapshotCanvasWrapper>
        <SplitPairBody
          baseUrl={baseUrl}
          headUrl={headUrl}
          baseImage={pair.base_image}
          headImage={image}
          headLabel={headBranch ?? t('Head')}
          altPrefix={getImageName(image)}
          overlayColor={overlayColor}
          overlayOpacity={overlayOpacity}
          diffImageKey={pair.diff_image_key}
          diffImageBaseUrl={diffImageBaseUrl}
        />
      </SnapshotCanvasWrapper>
    );
  } else if (effectiveDiffMode === 'wipe') {
    body = (
      <WipeCardBody
        baseUrl={baseUrl}
        headUrl={headUrl}
        baseImage={pair.base_image}
        headImage={image}
      />
    );
  } else {
    body = (
      <OnionCardBody
        baseUrl={baseUrl}
        headUrl={headUrl}
        baseImage={pair.base_image}
        headImage={image}
      />
    );
  }

  return (
    <DarkAware isDark={isDark}>
      <SnapshotVariantFrame
        isSelected={isSelected}
        data-snapshot-key={snapshotKey}
        onClick={handleSelect}
      >
        <CardHeader
          displayName={image.display_name}
          fileName={image.image_file_name}
          tags={image.tags}
          status={status}
          diffPercent={pair.diff}
          isDark={isDark}
          onToggleDark={toggleIsDark}
          copyData={pair}
          copyUrl={copyUrl}
          onDoubleClick={handleOpen}
          showBottomBorder={false}
          onCopyLink={onCopyLink}
          onCopyMetadata={onCopyMetadata}
          isViewed={isViewed}
          onToggleViewed={onToggleViewed}
        />
        {!isViewed && status === DiffStatus.ERRORED && <ErroredBanner />}
        {!isViewed && <Container padding="0 xl xl">{body}</Container>}
      </SnapshotVariantFrame>
    </DarkAware>
  );
});

export const ImageCard = memo(function ImageCardImpl({
  image,
  cardType,
  copyData,
  imageBaseUrl,
  isSelected,
  copyUrl,
  snapshotKey,
  onSelectSnapshot,
  onOpenSnapshot,
  onCopyLink,
  onCopyMetadata,
  isViewed = false,
  onToggleViewed,
}: {
  cardType: 'added' | 'removed' | 'renamed' | 'solo' | 'unchanged' | 'skipped';
  copyUrl: string;
  image: SnapshotImage;
  imageBaseUrl: string;
  isSelected: boolean;
  snapshotKey: string;
  copyData?: unknown;
  isViewed?: boolean;
  onCopyLink?: () => void;
  onCopyMetadata?: () => void;
  onOpenSnapshot?: (key: string) => void;
  onSelectSnapshot?: (key: string | null) => void;
  onToggleViewed?: () => void;
}) {
  const {isDark, toggleIsDark} = useCanvasTheme(image.canvas_theme);
  const imageUrl = getSnapshotImageUrl(imageBaseUrl, image);
  let status: DiffStatus | null;
  switch (cardType) {
    case 'solo':
      status = null;
      break;
    case 'added':
      status = DiffStatus.ADDED;
      break;
    case 'removed':
      status = DiffStatus.REMOVED;
      break;
    case 'renamed':
      status = DiffStatus.RENAMED;
      break;
    case 'skipped':
      status = DiffStatus.SKIPPED;
      break;
    case 'unchanged':
    default:
      status = DiffStatus.UNCHANGED;
  }

  const handleSelect = onSelectSnapshot
    ? (e: React.MouseEvent) => {
        e.stopPropagation();
        onSelectSnapshot(isSelected ? null : snapshotKey);
      }
    : undefined;
  const handleOpen = onOpenSnapshot ? () => onOpenSnapshot(snapshotKey) : undefined;

  return (
    <DarkAware isDark={isDark}>
      <SnapshotVariantFrame
        isSelected={isSelected}
        data-snapshot-key={snapshotKey}
        onClick={handleSelect}
      >
        <CardHeader
          displayName={image.display_name}
          fileName={image.image_file_name}
          tags={image.tags}
          status={status}
          isDark={isDark}
          onToggleDark={toggleIsDark}
          copyData={copyData ?? image}
          copyUrl={copyUrl}
          onDoubleClick={handleOpen}
          showBottomBorder={false}
          onCopyLink={onCopyLink}
          onCopyMetadata={onCopyMetadata}
          isViewed={isViewed}
          onToggleViewed={onToggleViewed}
        />
        {!isViewed && (
          <Container padding="0 xl xl">
            <ImageColumn src={imageUrl} alt={getImageName(image)} image={image} />
          </Container>
        )}
      </SnapshotVariantFrame>
    </DarkAware>
  );
});

export const CardHeader = memo(function CardHeaderImpl({
  displayName,
  fileName,
  tags,
  status,
  diffPercent,
  isDark,
  onToggleDark,
  copyData,
  copyUrl,
  onDoubleClick,
  showBottomBorder = true,
  onCopyLink,
  onCopyMetadata,
  isViewed = false,
  onToggleViewed,
}: {
  copyData: unknown;
  copyUrl: string;
  fileName: string;
  isDark: boolean;
  onToggleDark: () => void;
  diffPercent?: number | null;
  displayName?: string | null;
  isViewed?: boolean;
  onCopyLink?: () => void;
  onCopyMetadata?: () => void;
  onDoubleClick?: () => void;
  onToggleViewed?: () => void;
  showBottomBorder?: boolean;
  status?: DiffStatus | null;
  tags?: Record<string, string> | null;
}) {
  const {copy} = useCopyToClipboard();
  return (
    <CardHeaderRow onDoubleClick={onDoubleClick} $showBottomBorder={showBottomBorder}>
      <Flex align="center" justify="between" gap="md">
        <Flex align="center" width="fit-content" maxWidth="100%" minWidth="0">
          <Text size="md" bold ellipsis>
            {displayName ?? fileName}
          </Text>
          {displayName && (
            <IconButton
              aria-label={t('Copy file name')}
              tooltip={fileName}
              icon={<IconFile size="xs" />}
              onClick={e => {
                e.stopPropagation();
                copy(fileName, {successMessage: t('Copied file name')});
              }}
            />
          )}
        </Flex>
        <Flex align="center" gap="sm" flex="0 0 auto" onClick={e => e.stopPropagation()}>
          {status && <StatusBadge status={status} diffPercent={diffPercent} />}
          <IconButton
            aria-label={isDark ? t('Light preview') : t('Dark preview')}
            tooltip={isDark ? t('Light preview') : t('Dark preview')}
            icon={isDark ? <IconSun size="sm" /> : <IconMoon size="sm" />}
            onClick={onToggleDark}
          />
          <IconButton
            aria-label={t('Copy link to this snapshot')}
            tooltip={t('Copy link')}
            icon={<IconLink size="sm" />}
            onClick={() => {
              copy(copyUrl, {successMessage: t('Copied link to this snapshot')});
              onCopyLink?.();
            }}
          />
          <MetadataInfoButton copyData={copyData} onCopy={onCopyMetadata} />
          {onToggleViewed && (
            <ViewedCheckbox
              checked={isViewed}
              onChange={onToggleViewed}
              showHotkey
              aria-label={t('%s viewed', displayName ?? fileName)}
            />
          )}
        </Flex>
      </Flex>
      {tags && Object.keys(tags).length > 0 && <CollapsibleBadgeRow tags={tags} />}
    </CardHeaderRow>
  );
});

function MetadataTooltip({json}: {json: string}) {
  return (
    <Stack gap="xs" minWidth="260px">
      <MetadataHint>{t('Click info icon to copy metadata')}</MetadataHint>
      <CodeBlock language="json" hideCopyButton isRounded={false}>
        {json}
      </CodeBlock>
    </Stack>
  );
}

const METADATA_BLOCKLIST = new Set(['diff_image_key']);

function MetadataInfoButton({
  copyData,
  onCopy,
}: {
  copyData: unknown;
  onCopy?: () => void;
}) {
  const {copy} = useCopyToClipboard();
  const json = JSON.stringify(
    copyData,
    (k, v) => (METADATA_BLOCKLIST.has(k) || v === null ? undefined : v),
    2
  );

  return (
    <Flex
      align="center"
      onDoubleClick={e => e.stopPropagation()}
      onClick={e => e.stopPropagation()}
    >
      <Tooltip
        aria-label={t('Snapshot metadata')}
        title={<MetadataTooltip json={json} />}
        maxWidth={480}
      >
        <InfoIconButton
          type="button"
          aria-label={t('Copy metadata as JSON')}
          onClick={() => {
            copy(json, {successMessage: t('Copied metadata as JSON')});
            onCopy?.();
          }}
        >
          <IconInfo size="sm" />
        </InfoIconButton>
      </Tooltip>
    </Flex>
  );
}

const STATUS_VARIANT: Record<DiffStatus, ContentVariant | 'muted' | 'secondary'> = {
  [DiffStatus.CHANGED]: 'accent',
  [DiffStatus.ADDED]: 'success',
  [DiffStatus.REMOVED]: 'danger',
  [DiffStatus.RENAMED]: 'warning',
  [DiffStatus.UNCHANGED]: 'secondary',
  [DiffStatus.ERRORED]: 'danger',
  [DiffStatus.SKIPPED]: 'muted',
};

const StatusBadge = memo(function StatusBadgeImpl({
  status,
  diffPercent,
}: {
  status: DiffStatus;
  diffPercent?: number | null;
}) {
  if (status === DiffStatus.ERRORED) {
    return (
      <Tag variant="danger" icon={<IconWarning />}>
        {t('Failed to compare')}
      </Tag>
    );
  }

  let label: string;
  switch (status) {
    case DiffStatus.CHANGED:
      label =
        diffPercent === null || diffPercent === undefined
          ? t('Changed')
          : t(
              'Changed - %s',
              formatPercentage(diffPercent, diffPercent >= 0.01 ? 1 : 3, {
                minimumValue: 0.00001,
              })
            );
      break;
    case DiffStatus.ADDED:
      label = t('Added');
      break;
    case DiffStatus.REMOVED:
      label = t('Removed');
      break;
    case DiffStatus.RENAMED:
      label = t('Renamed');
      break;
    case DiffStatus.SKIPPED:
      label = t('Skipped');
      break;
    default:
      label = t('Unchanged');
  }

  return (
    <Text size="sm" bold variant={STATUS_VARIANT[status]}>
      {label}
    </Text>
  );
});

function IconButton({
  icon,
  'aria-label': ariaLabel,
  onClick,
  tooltip,
}: {
  'aria-label': string;
  icon: React.ReactNode;
  onClick?: (e: React.MouseEvent) => void;
  tooltip?: string;
}) {
  const button = (
    <Button
      size="xs"
      variant="transparent"
      icon={icon}
      aria-label={ariaLabel}
      onClick={onClick}
    />
  );
  if (!tooltip) {
    return button;
  }
  return (
    <Tooltip title={tooltip} skipWrapper>
      {button}
    </Tooltip>
  );
}

const CardHeaderRow = styled('div')<{$showBottomBorder?: boolean}>`
  display: flex;
  flex-direction: column;
  gap: ${p => p.theme.space['2xs']};
  padding: ${p => p.theme.space.lg} ${p => p.theme.space.xl};
  border-bottom: ${p =>
    p.$showBottomBorder ? `1px solid ${p.theme.tokens.border.secondary}` : 0};
`;

const InfoIconButton = styled('button')`
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  padding: 0;
  border: 0;
  background: transparent;
  cursor: pointer;
  color: ${p => p.theme.tokens.content.secondary};
  border-radius: ${p => p.theme.radius.sm};

  &:hover {
    color: ${p => p.theme.tokens.content.primary};
    background: ${p => p.theme.tokens.background.secondary};
  }

  &:focus-visible {
    outline: 2px solid ${p => p.theme.tokens.focus.default};
    outline-offset: 1px;
  }
`;

const MetadataHint = styled('div')`
  font-size: ${p => p.theme.font.size.xs};
  color: ${p => p.theme.tokens.content.secondary};
  padding-bottom: ${p => p.theme.space.xs};
  border-bottom: 1px solid ${p => p.theme.tokens.border.secondary};
`;
