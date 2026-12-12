import {useCallback} from 'react';

import {BreadcrumbItem} from 'sentry/components/replays/breadcrumbs/breadcrumbItem';
import {useReplayContext} from 'sentry/components/replays/replayContext';
import {useCrumbHandlers} from 'sentry/utils/replays/hooks/useCrumbHandlers';
import {useCurrentHoverTime} from 'sentry/utils/replays/playback/providers/useCurrentHoverTime';
import type {ReplayFrame} from 'sentry/utils/replays/types';

interface Props {
  allowShowSnippet: boolean;
  frame: ReplayFrame;
  index: number;
  onClick: ReturnType<typeof useCrumbHandlers>['onClickTimestamp'];
  onInspectorExpanded: (
    index: number,
    path: string,
    expandedState: Record<string, boolean>
  ) => void;
  onShowSnippet: (index: number) => void;
  showSnippet: boolean;
  startTimestampMs: number;
  className?: string;
  expandPaths?: string[];
  ref?: React.Ref<HTMLDivElement>;
  updateDimensions?: () => void;
}

export function BreadcrumbRow({
  className,
  expandPaths,
  frame,
  index,
  onClick,
  onInspectorExpanded,
  showSnippet,
  startTimestampMs,
  ref,
  onShowSnippet,
  updateDimensions,
  allowShowSnippet,
}: Props) {
  const {currentTime} = useReplayContext();
  const [currentHoverTime] = useCurrentHoverTime();

  const {onMouseEnter, onMouseLeave} = useCrumbHandlers();

  const handleObjectInspectorExpanded = useCallback(
    (path: any, expandedState: any) => onInspectorExpanded?.(index, path, expandedState),
    [index, onInspectorExpanded]
  );

  const handleShowSnippet = useCallback(() => {
    onShowSnippet(index);
  }, [index, onShowSnippet]);

  const hasOccurred = currentTime >= frame.offsetMs;
  const isBeforeHover =
    currentHoverTime === undefined || currentHoverTime >= frame.offsetMs;

  return (
    <BreadcrumbItem
      ref={ref}
      index={index}
      className={[
        className,
        hasOccurred ? 'beforeCurrentTime' : 'afterCurrentTime',
        currentHoverTime !== undefined &&
          (isBeforeHover ? 'beforeHoverTime' : 'afterHoverTime'),
      ]
        .filter(Boolean)
        .join(' ')}
      frame={frame}
      onClick={onClick}
      onMouseEnter={onMouseEnter}
      onMouseLeave={onMouseLeave}
      startTimestampMs={startTimestampMs}
      expandPaths={expandPaths}
      onInspectorExpanded={handleObjectInspectorExpanded}
      showSnippet={showSnippet}
      allowShowSnippet={allowShowSnippet}
      updateDimensions={updateDimensions}
      onShowSnippet={handleShowSnippet}
    />
  );
}
