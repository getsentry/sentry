import {Alert} from '@sentry/scraps/alert';

import {getWorkflowEngineResponseErrorMessage} from 'sentry/components/workflowEngine/getWorkflowEngineResponseErrorMessage';
import {t} from 'sentry/locale';
import type {RequestError} from 'sentry/utils/requestError/requestError';

type Props = {error?: RequestError | null};

export function ProjectCreationErrorAlert({error}: Props) {
  const message =
    error && error.status === undefined
      ? t(
          "We couldn't reach Sentry. Check your internet connection, then try creating the project again."
        )
      : getWorkflowEngineResponseErrorMessage(error?.responseJSON);

  if (!message) {
    return null;
  }

  return (
    <Alert.Container>
      <Alert variant="danger" showIcon={false} role="alert">
        {message}
      </Alert>
    </Alert.Container>
  );
}
