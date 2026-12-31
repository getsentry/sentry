import {useEffect, useState} from 'react';

import type {ModalRenderProps} from '@sentry/scraps/modal';

import {PipelineModal, type OpenPipelineModalOptions} from './modal';

type IntegrationPipeline = OpenPipelineModalOptions<'integration'>;

/**
 * Holds an install flow that runs inside a modal that is already open, in place
 * of a second modal that would replace it. Pass `openPipeline` to the install
 * as `modalParams.openPipeline`, then render `InModalPipeline` while `pipeline` is set.
 */
export function useInModalPipeline() {
  const [pipeline, setPipeline] = useState<IntegrationPipeline>();

  useEffect(() => () => pipeline?.onClose?.(), [pipeline]);

  return {
    pipeline,
    openPipeline: setPipeline,
    closePipeline: () => setPipeline(undefined),
  };
}

interface InModalPipelineProps extends ModalRenderProps {
  onClose: () => void;
  pipeline: IntegrationPipeline;
}

/**
 * The install flow in the host modal's header and body. Back and close return
 * to the host modal's own content.
 */
export function InModalPipeline({
  pipeline,
  onClose,
  ...modalProps
}: InModalPipelineProps) {
  return (
    <PipelineModal
      {...modalProps}
      type={pipeline.type}
      provider={pipeline.provider}
      initialData={pipeline.initialData}
      title={pipeline.title}
      description={pipeline.description}
      onComplete={pipeline.onComplete}
      onError={pipeline.onError}
      rejectedInitialDataMessage={pipeline.rejectedInitialDataMessage}
      onBack={onClose}
      closeModal={onClose}
    />
  );
}
