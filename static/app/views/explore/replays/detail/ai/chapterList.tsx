import {useMemo, useState} from 'react';
import styled from '@emotion/styled';
import {IconChevron} from '@sentry/icons/chevron';
import {IconFire} from '@sentry/icons/fire';
import {IconMegaphone} from '@sentry/icons/megaphone';

import {Alert} from '@sentry/scraps/alert';
import {Container} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';

import {EmptyMessage} from 'sentry/components/emptyMessage';
import {useReplayContext} from 'sentry/components/replays/replayContext';
import {t, tct} from 'sentry/locale';
import {trackAnalytics} from 'sentry/utils/analytics';
import {getReplayTabQuery, TabKey} from 'sentry/utils/replays/hooks/useActiveReplayTab';
import {useCrumbHandlers} from 'sentry/utils/replays/hooks/useCrumbHandlers';
import {useReplayReader} from 'sentry/utils/replays/playback/providers/replayReaderProvider';
import {useCurrentHoverTime} from 'sentry/utils/replays/playback/providers/useCurrentHoverTime';
import type {ReplayFrame} from 'sentry/utils/replays/types';
import {isErrorFrame, isFeedbackFrame} from 'sentry/utils/replays/types';
import {useLocation} from 'sentry/utils/useLocation';
import {useOrganization} from 'sentry/utils/useOrganization';
import {BreadcrumbRow} from 'sentry/views/explore/replays/detail/breadcrumbs/breadcrumbRow';
import {TimestampButton} from 'sentry/views/explore/replays/detail/timestampButton';

import type {TimeRanges} from './utils';
import {findChapterIndex} from './utils';

interface Props {
  timeRanges: TimeRanges;
}

export function ChapterList({timeRanges}: Props) {
  const replay = useReplayReader();
  const {currentTime, setCurrentTime} = useReplayContext();
  const onClickChapterTimestamp = (event: React.MouseEvent, start: number) => {
    event.stopPropagation();
    setCurrentTime(start - (replay?.getStartTimestampMs() ?? 0));
  };

  // do not include chapters that end before the start of the replay;
  // we filter these crumbs on the frontend anyway
  const chapterData = useMemo(() => {
    const replayStartMs = replay?.getStartTimestampMs() ?? 0;
    const chapters = timeRanges
      .filter(({period_end}) => period_end >= replayStartMs)
      .map(({period_title, period_start, period_end}) => ({
        title: period_title,
        start: period_start,
        end: period_end,
        breadcrumbs: [] as ReplayFrame[],
      }))
      .sort((a, b) => a.start - b.start);

    for (const frame of replay?.getSummaryChapterFrames() ?? []) {
      if (frame.timestampMs < replayStartMs) {
        continue;
      }
      chapters[findChapterIndex(chapters, frame.timestampMs)]?.breadcrumbs.push(frame);
    }
    return chapters;
  }, [timeRanges, replay]);

  const activeChapterIndex = findChapterIndex(
    chapterData,
    currentTime + (replay?.getStartTimestampMs() ?? 0)
  );

  if (!chapterData?.length) {
    return (
      <Container padding="xl">
        <Alert variant="info" showIcon={false}>
          {t('No chapters available for this replay.')}
        </Alert>
      </Container>
    );
  }

  return (
    <Container flex="1">
      {chapterData.map(({title, start, end, breadcrumbs}, i) => (
        <ChapterRow
          key={i}
          title={title}
          start={start}
          end={end}
          breadcrumbs={breadcrumbs}
          isActive={i === activeChapterIndex}
          onClickChapterTimestamp={onClickChapterTimestamp}
        />
      ))}
    </Container>
  );
}

function ChapterRow({
  title,
  start,
  end,
  breadcrumbs,
  isActive,
  onClickChapterTimestamp,
  className,
}: {
  breadcrumbs: ReplayFrame[];
  end: number;
  isActive: boolean;
  onClickChapterTimestamp: (event: React.MouseEvent, start: number) => void;
  start: number;
  title: string;
  className?: string;
}) {
  const replay = useReplayReader();
  const {currentTime, setCurrentTime} = useReplayContext();
  const organization = useOrganization();
  const location = useLocation();
  const {onClickTimestamp} = useCrumbHandlers();
  const [currentHoverTime] = useCurrentHoverTime();
  const [isHovered, setIsHovered] = useState(false);
  const [isOpen, setIsOpen] = useState(false);

  const startOffset = Math.max(start - (replay?.getStartTimestampMs() ?? 0), 0);
  const hasOccurred = currentTime >= startOffset;
  const isBeforeHover = currentHoverTime === undefined || currentHoverTime >= startOffset;

  const isError = breadcrumbs.some(isErrorFrame);
  const isFeedback = !isError && breadcrumbs.some(isFeedbackFrame);

  return (
    <ChapterWrapper
      data-is-error={isError}
      data-is-feedback={isFeedback}
      className={[
        className,
        hasOccurred ? 'beforeCurrentTime' : 'afterCurrentTime',
        isActive && 'activeChapter',
        currentHoverTime !== undefined &&
          (isBeforeHover ? 'beforeHoverTime' : 'afterHoverTime'),
      ]
        .filter(Boolean)
        .join(' ')}
      onMouseEnter={() => setIsHovered(true)}
      onMouseLeave={() => setIsHovered(false)}
      onToggle={e => setIsOpen(e.currentTarget.open)}
    >
      <Chapter
        onClick={() =>
          trackAnalytics('replay.ai-summary.chapter-clicked', {
            chapter_type: isError ? 'error' : isFeedback ? 'feedback' : undefined,
            organization,
          })
        }
      >
        <ChapterIconWrapper>
          {isError ? (
            isOpen || isHovered ? (
              <ChapterIconArrow direction="right" size="xs" variant="danger" />
            ) : (
              <IconFire size="xs" variant="danger" />
            )
          ) : isFeedback ? (
            isOpen || isHovered ? (
              <ChapterIconArrow direction="right" size="xs" variant="promotion" />
            ) : (
              <IconMegaphone size="xs" variant="promotion" />
            )
          ) : (
            <ChapterIconArrow direction="right" size="xs" />
          )}
        </ChapterIconWrapper>
        <ChapterTitle>
          <span style={{gridArea: 'title'}}>{title}</span>

          <ReplayTimestamp style={{gridArea: 'timestamp'}}>
            <TimestampButton
              startTimestampMs={replay?.getStartTimestampMs() ?? 0}
              timestampMs={start}
              onClick={event => {
                onClickChapterTimestamp(event, start);
              }}
            />
            -
            <TimestampButton
              startTimestampMs={replay?.getStartTimestampMs() ?? 0}
              timestampMs={end}
              onClick={event => {
                onClickChapterTimestamp(event, end);
              }}
            />
          </ReplayTimestamp>
        </ChapterTitle>
      </Chapter>
      <div>
        {!breadcrumbs.length && (
          <EmptyMessage>
            {tct(
              'No breadcrumbs for this chapter, but there may be [consoleLogs: console logs] or [networkRequests: network requests] that occurred during this window.',
              {
                consoleLogs: (
                  <Link
                    to={{
                      pathname: location.pathname,
                      query: {
                        ...getReplayTabQuery(location.query, TabKey.CONSOLE),
                        t: startOffset / 1000,
                      },
                    }}
                    onClick={() => setCurrentTime(startOffset)}
                  />
                ),
                networkRequests: (
                  <Link
                    to={{
                      pathname: location.pathname,
                      query: {
                        ...getReplayTabQuery(location.query, TabKey.NETWORK),
                        t: startOffset / 1000,
                      },
                    }}
                    onClick={() => setCurrentTime(startOffset)}
                  />
                ),
              }
            )}
          </EmptyMessage>
        )}
        {breadcrumbs.map((breadcrumb, j) => (
          <ChapterBreadcrumbRow
            frame={breadcrumb}
            index={j}
            onClick={onClickTimestamp}
            onInspectorExpanded={() => {}}
            onShowSnippet={() => {}}
            showSnippet={false}
            allowShowSnippet={false}
            startTimestampMs={replay?.getStartTimestampMs() ?? 0}
            key={`breadcrumb-${j}`}
          />
        ))}
      </div>
    </ChapterWrapper>
  );
}

const ChapterIconWrapper = styled('div')`
  display: flex;
  align-items: center;
  justify-content: center;
  padding: ${p => p.theme.space.xs};
  margin-right: ${p => p.theme.space.md};
  background-color: ${p => p.theme.tokens.background.primary};
  border-radius: 50%;
  z-index: 2; /* needs to be above "ChapterWrapper summary::after" */
`;

const ChapterIconArrow = styled(IconChevron)`
  details[open] & {
    transform: rotate(180deg);
  }
`;

const ChapterWrapper = styled('details')`
  width: 100%;
  position: relative;
  margin: 0;

  /* vertical line connecting items */
  summary::after {
    content: '';
    position: absolute;
    left: 16.5px;
    width: 1px;
    top: 1px;
    bottom: -9px;
    /* oxlint-disable-next-line @sentry/scraps/use-semantic-token */
    background: ${p => p.theme.tokens.border.secondary};
  }

  &:first-child summary::after {
    top: 12px;
  }

  &:last-child summary::after {
    bottom: 0;
    display: none; /* hide the vertical line for the last chapter */
  }

  &.activeChapter .beforeCurrentTime:last-child {
    border-bottom-color: ${p => p.theme.tokens.border.accent.vibrant};
  }

  /* the border-top is used to eliminate some of the top gap */

  &:hover {
    border-top: 1px solid ${p => p.theme.tokens.border.transparent.neutral.muted};
  }

  &:active {
    border-top: 1px solid ${p => p.theme.tokens.border.primary};
  }

  [data-is-feedback='true'] {
    &:hover {
      border-top: 1px solid ${p => p.theme.tokens.border.promotion.muted};
    }
  }

  [data-is-error='true'] {
    &:hover {
      border-top: 1px solid ${p => p.theme.tokens.border.danger.muted};
    }
  }
`;

const ChapterBreadcrumbRow = styled(BreadcrumbRow)`
  padding: ${p => p.theme.space.xs} ${p => p.theme.space.sm};

  &::before {
    display: none;
  }

  &:hover {
    background-color: ${p =>
      p.theme.tokens.interactive.transparent.neutral.background.hover};
  }

  &:active {
    background-color: ${p =>
      p.theme.tokens.interactive.transparent.neutral.background.active};
  }
`;

const Chapter = styled('summary')`
  cursor: pointer;
  display: flex;
  align-items: center;
  font-size: ${p => p.theme.font.size.lg};
  padding: 0 ${p => p.theme.space.sm};
  color: ${p => p.theme.tokens.content.primary};

  &:hover {
    background-color: ${p =>
      p.theme.tokens.interactive.transparent.neutral.background.hover};
  }

  &:active {
    background-color: ${p =>
      p.theme.tokens.interactive.transparent.neutral.background.active};
  }

  /* sorry */
  &:focus-visible {
    outline: none;
  }

  list-style-type: none;
  &::-webkit-details-marker {
    display: none;
  }

  [data-is-feedback='true'] & {
    color: ${p => p.theme.tokens.content.promotion};

    &:hover {
      background-color: ${p => p.theme.tokens.background.transparent.promotion.muted};
    }
  }

  [data-is-error='true'] & {
    color: ${p => p.theme.tokens.content.danger};

    &:hover {
      background-color: ${p => p.theme.tokens.background.transparent.danger.muted};
    }
  }
`;

const ChapterTitle = styled('div')`
  display: grid;
  grid-template-columns: auto auto;
  gap: ${p => p.theme.space.md};
  grid-template-areas: 'title timestamp';
  flex: 1;
  align-items: center;
  font-size: ${p => p.theme.font.size.md};
  padding: ${p => p.theme.space.md} 0;

  .activeChapter & {
    font-weight: ${p => p.theme.font.weight.sans.medium};
  }

  border-bottom: 1px solid ${p => p.theme.tokens.border.secondary};
  margin-bottom: -1px; /* Compensate for border to fully eliminate gap */

  details:last-child:not([open]) & {
    border-bottom: none;
  }
`;

const ReplayTimestamp = styled('span')`
  display: flex;
  gap: ${p => p.theme.space.xs};
  color: ${p => p.theme.tokens.content.primary};
  font-size: ${p => p.theme.font.size.sm};
  font-weight: ${p => p.theme.font.weight.sans.regular};
  justify-content: flex-end;
`;
