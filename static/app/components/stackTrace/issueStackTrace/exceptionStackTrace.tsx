import {Disclosure} from '@sentry/scraps/disclosure';
import {Container, Stack} from '@sentry/scraps/layout';
import {Separator} from '@sentry/scraps/separator';
import {Text} from '@sentry/scraps/text';

import {ErrorBoundary} from 'sentry/components/errorBoundary';
import {StacktraceBanners} from 'sentry/components/events/interfaces/crashContent/exception/banners/stacktraceBanners';
import {
  RelatedExceptionsTree,
  ToggleRelatedExceptionsButton,
  useHiddenExceptions,
} from 'sentry/components/stackTrace/exceptionGroup';
import {
  ExceptionDescription,
  ExceptionHeader,
} from 'sentry/components/stackTrace/exceptionHeader';
import {NativeIssueFrameActions} from 'sentry/components/stackTrace/native/frame/actions/nativeIssueActions';
import {RawStackTraceText} from 'sentry/components/stackTrace/rawStackTrace';
import {useStackTraceViewState} from 'sentry/components/stackTrace/stackTraceContext';
import {StackTraceFrameList} from 'sentry/components/stackTrace/stackTraceFrameList';
import type {StackTraceMeta} from 'sentry/components/stackTrace/types';
import {t, tn} from 'sentry/locale';
import type {Event, ExceptionValue} from 'sentry/types/event';
import type {Group} from 'sentry/types/group';
import type {StacktraceType} from 'sentry/types/stacktrace';
import {defined} from 'sentry/utils/defined';
import {isNativePlatform} from 'sentry/utils/platform';
import {useOrganization} from 'sentry/utils/useOrganization';

import {IssueFrameActions} from './issueFrameActions';
import {IssueStackTraceFrameContext} from './issueStackTraceFrameContext';
import {
  formatExceptionsAsText,
  getExceptionEntryMeta,
  getFirstVisibleStacktraceIndex,
  getIssueStackTracePlatform,
  getOrderedExceptions,
  resolveExceptionFields,
} from './utils';

interface IssueStackTraceFrameListProps {
  event: Event;
  hasScmSourceContext: boolean;
  stacktrace: StacktraceType | null;
  exceptionIndex?: number;
  groupingCurrentLevel?: Group['metadata']['current_level'];
  /** Leaves out frame actions and source context that need an authenticated request. */
  isShared?: boolean;
  meta?: StackTraceMeta;
  minifiedStacktrace?: StacktraceType;
}

interface IssueExceptionStackTraceProps {
  event: Event;
  values: ExceptionValue[];
  groupingCurrentLevel?: Group['metadata']['current_level'];
  hasScmSourceContext?: boolean;
  isShared?: boolean;
  isStandalone?: boolean;
}

export function IssueExceptionStackTrace({
  event,
  groupingCurrentLevel,
  hasScmSourceContext = false,
  isShared = false,
  isStandalone = false,
  values,
}: IssueExceptionStackTraceProps) {
  const {isMinified, isNewestFirst, view} = useStackTraceViewState();
  const {hiddenExceptions, toggleRelatedExceptions, expandException} =
    useHiddenExceptions(values);
  const {rawEntryMeta, exceptionValuesMeta} = getExceptionEntryMeta(event, isStandalone);
  const exceptions = getOrderedExceptions(values, isNewestFirst, view);
  const firstVisibleExceptionIndex = exceptions.findIndex(
    exception =>
      exception.mechanism?.parent_id === undefined ||
      !hiddenExceptions[exception.mechanism.parent_id]
  );
  const firstStacktraceIndex = getFirstVisibleStacktraceIndex(
    exceptions,
    isMinified,
    hiddenExceptions
  );

  if (exceptions.length === 0) {
    return <Text variant="muted">{t('No stack trace available')}</Text>;
  }

  if (view === 'raw') {
    return (
      <Container borderColor="primary" radius="md">
        <RawStackTraceText>
          {formatExceptionsAsText({
            exceptions,
            platform: event.platform,
            isMinified,
            isStandalone,
          })}
        </RawStackTraceText>
      </Container>
    );
  }

  if (exceptions.length === 1) {
    const exception = exceptions[0]!;
    const exceptionMeta = exceptionValuesMeta?.[exception.exceptionIndex];
    const {type, module, value} = resolveExceptionFields(exception, isMinified);
    const hasExceptionInfo = Boolean(type || value);

    return (
      <Stack gap="lg">
        {hasExceptionInfo ? (
          <Stack gap="sm">
            <Container>
              <ExceptionHeader type={type} module={module} />
            </Container>
            <ExceptionDescription
              value={value}
              mechanism={exception.mechanism}
              meta={exceptionMeta}
            />
          </Stack>
        ) : null}
        {exception.stacktrace && !isShared ? (
          <ErrorBoundary customComponent={null}>
            <StacktraceBanners event={event} stacktrace={exception.stacktrace} />
          </ErrorBoundary>
        ) : null}
        <IssueStackTraceFrameList
          event={event}
          exceptionIndex={isStandalone ? undefined : exception.exceptionIndex}
          groupingCurrentLevel={groupingCurrentLevel}
          hasScmSourceContext={hasScmSourceContext}
          isShared={isShared}
          meta={isStandalone ? rawEntryMeta : exceptionMeta?.stacktrace}
          minifiedStacktrace={exception.rawStacktrace ?? undefined}
          stacktrace={exception.stacktrace}
        />
      </Stack>
    );
  }

  return (
    <Stack gap="lg">
      <Text variant="muted">
        {tn(
          'There is %s chained exception in this event.',
          'There are %s chained exceptions in this event.',
          exceptions.length
        )}
      </Text>
      <Separator orientation="horizontal" borderColor="primary" />
      {exceptions.map((exception, index) => {
        if (
          exception.mechanism?.parent_id !== undefined &&
          hiddenExceptions[exception.mechanism.parent_id]
        ) {
          return null;
        }

        const exceptionId = exception.mechanism?.exception_id;
        const {type, module, value} = resolveExceptionFields(exception, isMinified);

        return (
          <Disclosure
            key={exceptionId ?? exception.exceptionIndex}
            defaultExpanded={
              index === firstVisibleExceptionIndex || index === firstStacktraceIndex
            }
            id={defined(exceptionId) ? `exception-${exceptionId}` : undefined}
          >
            <Disclosure.Title
              trailingItems={
                <ToggleRelatedExceptionsButton
                  exception={exception}
                  hiddenExceptions={hiddenExceptions}
                  toggleRelatedExceptions={toggleRelatedExceptions}
                  values={values}
                />
              }
            >
              <ExceptionHeader type={type} module={module} />
            </Disclosure.Title>
            <Disclosure.Content>
              <Stack gap="sm">
                <ExceptionDescription
                  value={value}
                  mechanism={exception.mechanism}
                  meta={exceptionValuesMeta?.[exception.exceptionIndex]}
                  gap="lg"
                />
                <RelatedExceptionsTree
                  exception={exception}
                  allExceptions={values}
                  newestFirst={isNewestFirst}
                  onExceptionClick={expandException}
                />
                {exception.stacktrace &&
                index === firstVisibleExceptionIndex &&
                !isShared ? (
                  <ErrorBoundary customComponent={null}>
                    <StacktraceBanners event={event} stacktrace={exception.stacktrace} />
                  </ErrorBoundary>
                ) : null}
                <IssueStackTraceFrameList
                  event={event}
                  exceptionIndex={exception.exceptionIndex}
                  groupingCurrentLevel={groupingCurrentLevel}
                  hasScmSourceContext={hasScmSourceContext}
                  isShared={isShared}
                  meta={exceptionValuesMeta?.[exception.exceptionIndex]?.stacktrace}
                  minifiedStacktrace={exception.rawStacktrace ?? undefined}
                  stacktrace={exception.stacktrace}
                />
              </Stack>
            </Disclosure.Content>
          </Disclosure>
        );
      })}
    </Stack>
  );
}

export function IssueStackTraceFrameList({
  isShared,
  ...props
}: IssueStackTraceFrameListProps) {
  const organization = useOrganization();
  const platform = getIssueStackTracePlatform(
    organization,
    props.event,
    props.stacktrace
  );
  if (isShared) {
    return <StackTraceFrameList {...props} platform={platform} />;
  }

  return (
    <StackTraceFrameList
      {...props}
      platform={platform}
      frameActionsComponent={
        isNativePlatform(platform) ? NativeIssueFrameActions : IssueFrameActions
      }
      frameContextComponent={IssueStackTraceFrameContext}
    />
  );
}
