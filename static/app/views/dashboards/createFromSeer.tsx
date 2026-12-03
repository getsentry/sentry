import {memo, useCallback, useEffect, useRef, useState} from 'react';
import * as Sentry from '@sentry/react';
import {parseAsInteger, useQueryState} from 'nuqs';

import {toast} from '@sentry/scraps/toast';

import {ErrorBoundary} from 'sentry/components/errorBoundary';
import {t} from 'sentry/locale';
import {useOrganization} from 'sentry/utils/useOrganization';

import {WidgetErrorProvider} from './contexts/widgetErrorContext';
import {CreateFromSeerLoading} from './createFromSeerLoading';
import {CreateFromSeerPrompt} from './createFromSeerPrompt';
import {statusIsTerminal, validateDashboardAndRecordMetrics} from './createFromSeerUtils';
import {DashboardChatPanel, type WidgetError} from './dashboardChatPanel';
import {EMPTY_DASHBOARD} from './data';
import {DashboardDetailWithInjectedProps as DashboardDetail} from './detail';
import type {Widget} from './types';
import {DashboardState} from './types';
import {useSeerDashboardSession} from './useSeerDashboardSession';

function reportWidgetError(seerRunId: number | null, error: WidgetError) {
  Sentry.withScope(scope => {
    scope.setFingerprint(['generated-dashboard-widget-query-error']);
    scope.setTag('seer.run_id', seerRunId);
    scope.setLevel('error');
    Sentry.captureMessage('Generated dashboard widget query error', {
      extra: {widget_title: error.widgetTitle, error_message: error.errorMessage},
    });
  });
}

export default function CreateFromSeer() {
  const organization = useOrganization();
  const [seerRunId] = useQueryState('seerRunId', parseAsInteger);

  const [dashboard, setDashboard] = useState(EMPTY_DASHBOARD);

  // Additional guards to prevent duplicate metrics recording and on reload
  const hasValidatedRef = useRef(false);
  const hasSeenNonTerminalRef = useRef(false);

  // Prevent repeat errors on the same widget
  const reportedWidgetErrors = useRef(new Set<string>());
  // Maps widget tempId to error message
  const widgetErrorsMap = useRef(new Map<string, WidgetError>());
  // The completion hook can still reject the rendered dashboard and ask Seer for a
  // fix, which replaces it. Hold widget errors until the session stays terminal
  // through the post-complete poll so superseded dashboards are not reported.
  const pendingWidgetErrors = useRef(new Map<string, WidgetError>());
  const isSettledRef = useRef(false);

  const handleDashboardUpdate = useCallback(
    (data: {title: string; widgets: Widget[]}) => {
      const newDashboard = {...EMPTY_DASHBOARD, title: data.title, widgets: data.widgets};
      setDashboard(newDashboard);
      reportedWidgetErrors.current.clear();
      pendingWidgetErrors.current.clear();
    },
    []
  );

  const handlePostCompletePollEnd = useCallback(() => {
    isSettledRef.current = true;
    pendingWidgetErrors.current.forEach(error => reportWidgetError(seerRunId, error));
    pendingWidgetErrors.current.clear();

    if (!hasValidatedRef.current && hasSeenNonTerminalRef.current) {
      hasValidatedRef.current = true;
      validateDashboardAndRecordMetrics({
        organization,
        dashboard,
        seerRunId,
        source: 'create',
      });
    }
  }, [organization, dashboard, seerRunId]);

  const {session, isUpdating, setIsUpdating, isError, sendFollowUpMessage} =
    useSeerDashboardSession({
      seerRunId,
      onDashboardUpdate: handleDashboardUpdate,
      onPostCompletePollEnd: handlePostCompletePollEnd,
    });

  const sessionStatus = session?.status ?? null;

  useEffect(() => {
    if (sessionStatus !== null && !statusIsTerminal(sessionStatus)) {
      hasSeenNonTerminalRef.current = true;
      hasValidatedRef.current = false;
      isSettledRef.current = false;
      pendingWidgetErrors.current.clear();
    }
  }, [sessionStatus]);

  const handleWidgetError = useCallback(
    (widget: Widget, errorMessage: string) => {
      const errorKey = `${widget.title}:${errorMessage}`;
      if (reportedWidgetErrors.current.has(errorKey)) {
        return;
      }
      reportedWidgetErrors.current.add(errorKey);
      const error = {widgetTitle: widget.title, errorMessage};
      if (widget.tempId !== undefined) {
        widgetErrorsMap.current.set(widget.tempId, error);
      }

      if (isSettledRef.current) {
        reportWidgetError(seerRunId, error);
      } else {
        pendingWidgetErrors.current.set(errorKey, error);
      }
    },
    [seerRunId]
  );

  useEffect(() => {
    if (sessionStatus === 'error' || isError) {
      toast.error(t('Failed to generate dashboard'));
      Sentry.metrics.count('dashboards.seer.generation.session.error', 1, {
        attributes: {organization_slug: organization.slug},
      });
    }
  }, [sessionStatus, isError, organization.slug]);

  const sendMessage = useCallback(
    async (message: string) => {
      if (!seerRunId) {
        return;
      }
      setIsUpdating(true);
      hasValidatedRef.current = false;
      reportedWidgetErrors.current.clear();
      await sendFollowUpMessage(message);
    },
    [seerRunId, setIsUpdating, sendFollowUpMessage]
  );

  if (!seerRunId) {
    return <CreateFromSeerPrompt />;
  }

  const isLoading = !statusIsTerminal(sessionStatus) && !isError;

  if (isLoading && !isUpdating) {
    return <CreateFromSeerLoading blocks={session?.blocks ?? []} seerRunId={seerRunId} />;
  }

  // oxlint-disable-next-line react/refs
  const widgetErrors: WidgetError[] = dashboard.widgets.flatMap(widget => {
    if (widget.tempId === undefined) {
      return [];
    }
    const error = widgetErrorsMap.current.get(widget.tempId);
    return error ? [error] : [];
  });

  return (
    <ErrorBoundary>
      <WidgetErrorProvider value={handleWidgetError}>
        <MemoizedDashboardDetail
          initialState={DashboardState.PREVIEW}
          dashboard={dashboard}
        />
        <DashboardChatPanel
          blocks={session?.blocks ?? []}
          pendingUserInput={session?.pending_user_input}
          onSend={sendMessage}
          isUpdating={isUpdating}
          isError={sessionStatus === 'error'}
          widgetErrors={widgetErrors}
        />
      </WidgetErrorProvider>
    </ErrorBoundary>
  );
}

const MemoizedDashboardDetail = memo(DashboardDetail);
