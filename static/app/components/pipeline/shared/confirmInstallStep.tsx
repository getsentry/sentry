import type {ReactNode} from 'react';

import {Button} from '@sentry/scraps/button';
import {Stack} from '@sentry/scraps/layout';
import {Heading, Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';

interface ConfirmInstallStepProps {
  advance: (data: {state: string}) => void;
  buttonLabel: string;
  /**
   * What connecting means for the organization. Names the organization.
   */
  description: ReactNode;
  heading: string;
  isAdvancing: boolean;
  /**
   * The pipeline signature the backend checks when the user confirms. Undefined
   * until the step data has loaded.
   */
  state: string | undefined;
  /**
   * The external workspace being connected, e.g. a Jira site URL.
   */
  workspace: string | undefined;
  workspaceLabel: string;
}

/**
 * Confirms an install that started outside Sentry, such as from a link on a
 * marketplace or app settings page. The install data is already bound to the
 * pipeline when the modal opens.
 *
 * It never advances on its own: a copied install link could connect someone
 * else's workspace to the user's organization, so it shows the workspace and
 * organization and waits for the user to confirm.
 */
export function ConfirmInstallStep({
  advance,
  buttonLabel,
  description,
  heading,
  isAdvancing,
  state,
  workspace,
  workspaceLabel,
}: ConfirmInstallStepProps) {
  return (
    <Stack gap="lg" align="start">
      <Heading as="h3">{heading}</Heading>

      <Text>{description}</Text>

      {workspace && (
        <Text>
          {workspaceLabel}{' '}
          <Text as="span" bold>
            {workspace}
          </Text>
        </Text>
      )}

      <Text variant="warning">
        {t(
          'If you did not start this installation yourself, do not continue — the link may have been sent to you by someone else.'
        )}
      </Text>

      <Button
        variant="primary"
        busy={isAdvancing}
        disabled={!state}
        onClick={() => state && advance({state})}
      >
        {buttonLabel}
      </Button>
    </Stack>
  );
}
