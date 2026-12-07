import {getStacktracePlatform} from 'sentry/components/events/interfaces/utils';
import {StackTraceDisplayOptionsProvider} from 'sentry/components/stackTrace/displayOptionsContext';
import {NativeIssueFrameActions} from 'sentry/components/stackTrace/native/frame/actions/nativeIssueActions';
import {StackTraceFrameList} from 'sentry/components/stackTrace/stackTraceFrameList';
import type {Event} from 'sentry/types/event';
import type {StacktraceType} from 'sentry/types/stacktrace';
import {isNativePlatform} from 'sentry/utils/platform';

import {IssueFrameActions} from './issueFrameActions';

interface IssueStackTracePreviewProps {
  event: Event;
  stacktrace: StacktraceType;
  groupingCurrentLevel?: number;
}

/** Collapsed, borderless frames for hovercards and quick context. */
export function IssueStackTracePreview({
  event,
  groupingCurrentLevel,
  stacktrace,
}: IssueStackTracePreviewProps) {
  const platform = getStacktracePlatform(event, stacktrace);
  const isNative = isNativePlatform(platform);
  const hasInAppFrames = stacktrace.frames?.some(frame => frame.inApp);

  return (
    <StackTraceDisplayOptionsProvider
      platform={platform}
      defaultView={isNative && !hasInAppFrames ? 'full' : 'app'}
    >
      <StackTraceFrameList
        borderless
        collapseAll
        event={event}
        frameActionsComponent={isNative ? NativeIssueFrameActions : IssueFrameActions}
        groupingCurrentLevel={groupingCurrentLevel}
        isHoverPreviewed
        platform={platform}
        stacktrace={stacktrace}
      />
    </StackTraceDisplayOptionsProvider>
  );
}
