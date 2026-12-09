import {lazy} from 'react';
import {css} from '@emotion/react';
import {IconFix} from '@sentry/icons/fix';
import {skipToken, useQuery} from '@tanstack/react-query';

import {Button} from '@sentry/scraps/button';
import {Flex} from '@sentry/scraps/layout';
import {useModal} from '@sentry/scraps/modal';

import {
  prepareSourceMapDebuggerFrameInformation,
  sourceMapDebugApiOptions,
} from 'sentry/components/events/interfaces/crashContent/exception/useSourceMapDebuggerData';
import {LazyLoad} from 'sentry/components/lazyLoad';
import {VALID_SOURCE_MAP_DEBUGGER_FILE_EXTENSIONS} from 'sentry/components/stackTrace/frame/actions/utils';
import {
  useStackTraceContext,
  useStackTraceFrameContext,
} from 'sentry/components/stackTrace/stackTraceContext';
import {t} from 'sentry/locale';
import {trackAnalytics} from 'sentry/utils/analytics';
import {useOrganization} from 'sentry/utils/useOrganization';

const LazySourceMapsDebuggerModal = lazy(() =>
  import('sentry/components/events/interfaces/sourceMapsDebuggerModal').then(module => ({
    default: module.SourceMapsDebuggerModal,
  }))
);

export function IssueSourceMapsDebuggerAction() {
  const {openModal} = useModal();

  const {frame, event, frameIndex} = useStackTraceFrameContext();
  const {exceptionIndex, hideSourceMapDebugger, project} = useStackTraceContext();
  const organization = useOrganization({allowNull: true});

  const frameHasValidFileEndingForSourceMapDebugger =
    VALID_SOURCE_MAP_DEBUGGER_FILE_EXTENSIONS.some(
      ending =>
        (frame.absPath ?? '').endsWith(ending) || (frame.filename ?? '').endsWith(ending)
    );
  const frameCanShowSourceMapDebuggerButton =
    !frame.context?.length &&
    !hideSourceMapDebugger &&
    frame.inApp &&
    frameHasValidFileEndingForSourceMapDebugger;

  // Each frame calls this hook, but they share one query key, so the
  // request runs once per event and only if some frame could show the button.
  const {data: sourceMapDebuggerData} = useQuery(
    sourceMapDebugApiOptions(
      frameCanShowSourceMapDebuggerButton
        ? {
            organizationSlug: organization?.slug,
            projectSlug: project?.slug ?? '',
            eventId: event.id,
            sdkName: event.sdk?.name ?? null,
          }
        : skipToken
    )
  );
  const debuggerFrame =
    exceptionIndex === undefined
      ? undefined
      : sourceMapDebuggerData?.exceptions[exceptionIndex]?.frames[frameIndex];
  const frameSourceResolutionResults =
    debuggerFrame && sourceMapDebuggerData
      ? prepareSourceMapDebuggerFrameInformation(
          sourceMapDebuggerData,
          debuggerFrame,
          event,
          project?.platform
        )
      : undefined;

  const shouldShowSourceMapDebuggerButton =
    frameCanShowSourceMapDebuggerButton &&
    !!frameSourceResolutionResults &&
    !frameSourceResolutionResults.frameIsResolved;

  if (!shouldShowSourceMapDebuggerButton || !frameSourceResolutionResults) {
    return null;
  }

  const sourceMapDebuggerAnalytics = {
    organization,
    project_id: event.projectID,
    event_id: event.id,
    event_platform: event.platform,
    sdk_name: event.sdk?.name,
    sdk_version: event.sdk?.version,
  };

  return (
    <Button
      size="zero"
      variant="secondary"
      onClick={mouseEvent => {
        mouseEvent.stopPropagation();
        trackAnalytics(
          'source_map_debug_blue_thunder.modal_opened',
          sourceMapDebuggerAnalytics
        );

        openModal(
          modalProps => (
            <LazyLoad
              LazyComponent={LazySourceMapsDebuggerModal}
              analyticsParams={sourceMapDebuggerAnalytics}
              sourceResolutionResults={frameSourceResolutionResults}
              organization={organization ?? undefined}
              projectId={event.projectID}
              {...modalProps}
            />
          ),
          {
            modalCss: css`
              max-width: 800px;
              width: 100%;
            `,
            onClose: () => {
              trackAnalytics(
                'source_map_debug_blue_thunder.modal_closed',
                sourceMapDebuggerAnalytics
              );
            },
          }
        );
      }}
    >
      <Flex as="span" display="inline-flex" align="center" gap="xs">
        <IconFix size="xs" />
        <span>{t('Unminify Code')}</span>
      </Flex>
    </Button>
  );
}
