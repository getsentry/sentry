import {IconSubtract} from '@sentry/icons/subtract';

import {Tag} from '@sentry/scraps/badge';
import {Button} from '@sentry/scraps/button';
import {Confirm} from '@sentry/scraps/confirm';
import {Table} from '@sentry/scraps/table';
import {Tooltip} from '@sentry/scraps/tooltip';

import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {TimeSince} from 'sentry/components/timeSince';
import {t} from 'sentry/locale';

import {MessageType, type TempestCredentials} from './types';

export function CredentialRow({
  credential,
  isRemoving,
  removeCredential,
}: {
  credential: TempestCredentials;
  isRemoving: boolean;
  removeCredential?: (data: {id: number}) => void;
}) {
  return (
    <Table.Row>
      <Table.RowCell gap="md">{credential.clientId}</Table.RowCell>

      <Table.RowCell>
        <StatusTag statusType={getStatusType(credential)} message={credential.message} />
      </Table.RowCell>

      <Table.RowCell>
        <TimeSince date={credential.dateAdded} />
      </Table.RowCell>

      <Table.RowCell>
        {credential.createdByEmail ? credential.createdByEmail : '\u2014'}
      </Table.RowCell>

      <Table.RowCell justify="end">
        <Tooltip
          title={t('You do not have permission to remove credentials.')}
          disabled={!!removeCredential}
        >
          <Confirm
            message={t('Are you sure you want to remove the credentials?')}
            onConfirm={
              removeCredential ? () => removeCredential({id: credential.id}) : undefined
            }
            disabled={isRemoving || !removeCredential}
          >
            <Button
              size="xs"
              disabled={isRemoving || !removeCredential}
              aria-label={t('Remove credentials')}
              icon={isRemoving ? <LoadingIndicator mini /> : <IconSubtract size="xs" />}
            >
              {t('Remove')}
            </Button>
          </Confirm>
        </Tooltip>
      </Table.RowCell>
    </Table.Row>
  );
}

type StatusTagProps = {
  statusType: 'error' | 'success' | 'pending' | 'warning';
  message?: string;
};

const STATUS_CONFIG = {
  error: {label: 'Error', type: 'danger'},
  success: {label: 'Active', type: 'muted'},
  pending: {label: 'Pending', type: 'info'},
  warning: {label: 'Active', type: 'warning'},
} as const;

function StatusTag({statusType, message}: StatusTagProps) {
  const config = STATUS_CONFIG[statusType];
  return (
    <Tooltip title={message} skipWrapper>
      <Tag variant={config.type}>{config.label}</Tag>
    </Tooltip>
  );
}

function getStatusType(credential: {
  message: TempestCredentials['message'];
  messageType: TempestCredentials['messageType'];
}) {
  if (credential.messageType === null) {
    // If messageType is null, it is pending and still it wasn't validated
    return 'pending';
  }

  if (credential.messageType === MessageType.ERROR) {
    return 'error';
  }

  if (credential.messageType === MessageType.WARNING) {
    return 'warning';
  }

  return 'success';
}
