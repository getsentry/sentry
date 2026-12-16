import {Fragment, useEffect, useEffectEvent} from 'react';
import {IconArrow} from '@sentry/icons/arrow';
import {IconRefresh} from '@sentry/icons/refresh';
import {AnimatePresence, motion} from 'motion/react';

import {Alert} from '@sentry/scraps/alert';
import {Button} from '@sentry/scraps/button';
import {Flex, Grid, Stack} from '@sentry/scraps/layout';
import type {ModalRenderProps} from '@sentry/scraps/modal/store';
import {openModal} from '@sentry/scraps/modal/store';
import {Heading, Text} from '@sentry/scraps/text';

import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {ProgressRing} from 'sentry/components/progressRing';
import {t} from 'sentry/locale';

import type {
  CompletionDataFor,
  ProvidersByType,
  RegisteredPipelineType,
} from './registry';
import {usePipeline} from './usePipeline';

interface PipelineModalProps<
  T extends RegisteredPipelineType,
  P extends ProvidersByType[T] = ProvidersByType[T],
> extends ModalRenderProps {
  provider: P;
  type: T;
  /** Overrides the step's default descriptive copy. */
  description?: React.ReactNode;
  initialData?: Record<string, string>;
  /**
   * Shows a back button in the header, for a host modal that shows the flow in place of its
   * own content. Clicking it calls this.
   */
  onBack?: () => void;
  onComplete?: (data: CompletionDataFor<T, P>) => void;
  onError?: (error: string) => void;
  /** Overrides the header title (defaults to the pipeline's `actionTitle`). */
  title?: string;
}

/**
 * The flow's header and body. `openPipelineModal` shows it in a modal of its own.
 *
 * A modal that's already open can show it in place of its own content instead, since opening a
 * second modal would replace the first. The host passes its own modal props, with `closeModal`
 * swapped for a function that goes back to the host's content. The flow calls it when it
 * finishes. The host also calls the flow's `onClose` when the user leaves early, by going back or
 * by closing the host, as closing the flow's own modal would.
 */
export function PipelineModal<
  T extends RegisteredPipelineType,
  P extends ProvidersByType[T] = ProvidersByType[T],
>({
  Header,
  Body,
  closeModal,
  type,
  provider,
  initialData,
  onBack,
  onComplete,
  onError,
  title,
  description,
}: PipelineModalProps<T, P>) {
  const handleComplete = (data: CompletionDataFor<T, P>) => {
    onComplete?.(data);
    closeModal();
  };

  const pipeline = usePipeline(type, provider, {
    onComplete: handleComplete,
    initialData,
    description,
  });
  const {stepDefinition} = pipeline;
  const canRestart = pipeline.definition.restartable !== false;
  // Keeps `onError` out of the deps below. Every distinct error is reported, so a
  // retry that fails again reports again.
  const reportError = useEffectEvent((error: string) => {
    onError?.(error);
  });

  useEffect(() => {
    if (pipeline.error) {
      reportError(pipeline.error);
    }
  }, [pipeline.error]);

  const stepText = (
    <Text variant="muted">
      {t(
        'Step %s of %s: %s',
        pipeline.stepIndex + 1,
        pipeline.totalSteps,
        stepDefinition?.shortDescription
      )}
    </Text>
  );

  const loading = pipeline.isInitializing || pipeline.isAdvancing;
  const titleText = <Heading as="h4">{title ?? pipeline.definition.actionTitle}</Heading>;

  return (
    <Fragment>
      <Header closeButton>
        {onBack ? (
          <Flex align="center" gap="sm">
            <Button
              size="zero"
              variant="transparent"
              icon={<IconArrow direction="left" />}
              aria-label={t('Back')}
              onClick={onBack}
            />
            {titleText}
          </Flex>
        ) : (
          titleText
        )}
      </Header>
      <Body>
        <Stack gap="2xl">
          {!pipeline.isComplete && pipeline.totalSteps > 1 && (
            <Grid columns="1fr max-content">
              <Flex gap="md" align="center">
                <ProgressRing
                  maxValue={pipeline.totalSteps}
                  value={pipeline.stepIndex + 1}
                  text={pipeline.stepIndex + 1}
                  animate
                />
                <Grid>
                  <AnimatePresence>
                    <motion.div
                      key={stepDefinition?.stepId}
                      initial={pipeline.stepIndex === 0 ? {} : {y: -15, opacity: 0}}
                      animate={{y: 0, opacity: 1}}
                      exit={{y: 15, opacity: 0}}
                      transition={{duration: 0.2}}
                      style={{gridColumn: 1, gridRow: 1}}
                    >
                      {stepText}
                    </motion.div>
                  </AnimatePresence>
                </Grid>
              </Flex>
              <Flex gap="md" align="center">
                {loading && (
                  <LoadingIndicator
                    mini
                    size={20}
                    style={{margin: 0, height: 20, width: 20}}
                  />
                )}
                {canRestart && pipeline.stepIndex !== 0 && (
                  <Button
                    size="zero"
                    variant="transparent"
                    onClick={pipeline.restart}
                    icon={<IconRefresh size="xs" variant="muted" />}
                    tooltipProps={{title: t('Restart flow')}}
                    aria-label={t('Restart flow')}
                  />
                )}
              </Flex>
            </Grid>
          )}

          {pipeline.error && (
            <Alert
              variant="danger"
              role="alert"
              trailingItems={
                canRestart && (
                  <Alert.Button onClick={pipeline.restart}>
                    {t('Start over')}
                  </Alert.Button>
                )
              }
            >
              {pipeline.error}
            </Alert>
          )}
          {pipeline.view}
        </Stack>
      </Body>
    </Fragment>
  );
}

export interface OpenPipelineModalOptions<
  T extends RegisteredPipelineType,
  P extends ProvidersByType[T] = ProvidersByType[T],
> {
  provider: P;
  type: T;
  description?: React.ReactNode;
  initialData?: Record<string, string>;
  onClose?: () => void;
  onComplete?: (data: CompletionDataFor<T, P>) => void;
  onError?: (error: string) => void;
  title?: string;
}

export function openPipelineModal<
  T extends RegisteredPipelineType,
  P extends ProvidersByType[T] = ProvidersByType[T],
>({
  type,
  provider,
  initialData,
  onComplete,
  onClose,
  onError,
  title,
  description,
}: OpenPipelineModalOptions<T, P>) {
  openModal(
    deps => (
      <PipelineModal
        {...deps}
        type={type}
        provider={provider}
        initialData={initialData}
        onComplete={onComplete}
        onError={onError}
        title={title}
        description={description}
      />
    ),
    // Not 'all': a backdrop click must not lose a half-finished install flow.
    {onClose, closeEvents: 'escape-key'}
  );
}
