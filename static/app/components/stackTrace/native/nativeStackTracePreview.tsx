import {isStacktraceNewestFirst} from 'sentry/components/events/interfaces/utils';
import {StackTraceDisplayOptionsProvider} from 'sentry/components/stackTrace/displayOptionsContext';
import {FrameContent} from 'sentry/components/stackTrace/frame/frameContent';
import type {Event} from 'sentry/types/event';
import type {PlatformKey} from 'sentry/types/platform';
import type {StacktraceType} from 'sentry/types/stacktrace';

import {NativeIssueFrameActions} from './frame/actions/nativeIssueActions';
import {NativeStackTraceFrames} from './nativeStackTraceFrames';
import {NativeStackTraceProvider} from './nativeStackTraceProvider';

interface NativeStackTracePreviewProps {
  event: Event;
  platform: PlatformKey;
  stacktrace: StacktraceType;
  collapseAll?: boolean;
  groupingCurrentLevel?: number;
  maxDepth?: number;
}

export function NativeStackTracePreview({
  collapseAll = true,
  event,
  groupingCurrentLevel,
  maxDepth,
  platform,
  stacktrace,
}: NativeStackTracePreviewProps) {
  return (
    <StackTraceDisplayOptionsProvider
      platform={platform}
      defaultView={stacktrace.frames?.some(frame => frame.inApp) ? 'app' : 'full'}
      defaultIsNewestFirst={isStacktraceNewestFirst()}
    >
      <NativeStackTraceProvider
        collapseAll={collapseAll}
        event={event}
        groupingCurrentLevel={groupingCurrentLevel}
        maxDepth={maxDepth}
        isHoverPreviewed
        platform={platform}
        stacktrace={stacktrace}
      >
        <NativeStackTraceFrames
          borderless
          frameActionsComponent={NativeIssueFrameActions}
          frameContextComponent={FrameContent}
        />
      </NativeStackTraceProvider>
    </StackTraceDisplayOptionsProvider>
  );
}
