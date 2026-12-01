import styled from '@emotion/styled';
import {IconDelete} from '@sentry/icons/delete';

import {Button, LinkButton} from '@sentry/scraps/button';
import {Confirm} from '@sentry/scraps/confirm';
import {DateTime} from '@sentry/scraps/dateTime';
import type {TableColumnConfig} from '@sentry/scraps/table';
import {Text} from '@sentry/scraps/text';

import {SimpleTable} from 'sentry/components/tables/simpleTable';
import {t} from 'sentry/locale';
import type {InternalAppApiToken} from 'sentry/types/user';
import {tokenPreview} from 'sentry/views/settings/organizationAuthTokens/tokenUtils';

export const API_TOKEN_COLUMNS: TableColumnConfig[] = [
  {key: 'token'},
  {key: 'created'},
  {key: 'scopes'},
  {key: 'actions', width: 'min-content'},
];

type Props = {
  onRemove: (token: InternalAppApiToken) => void;
  token: InternalAppApiToken;
  canEdit?: boolean;
  onRemoveConfirmMessage?: string;
};

export function ApiTokenRow({
  token,
  onRemove,
  canEdit = false,
  onRemoveConfirmMessage,
}: Props) {
  return (
    <SimpleTable.Row>
      <SimpleTable.RowCell direction="column" align="start" gap="xs">
        {token.name && <Text wordBreak="break-word">{token.name}</Text>}
        <Text variant="muted" aria-label={t('Token preview')} wordBreak="break-word">
          {tokenPreview('')}
          <wbr />
          {token.tokenLastCharacters}
        </Text>
      </SimpleTable.RowCell>
      <SimpleTable.RowCell>
        <DateTime date={token.dateCreated} />
      </SimpleTable.RowCell>
      <SimpleTable.RowCell>
        <ScopeList>{token.scopes.join(', ')}</ScopeList>
      </SimpleTable.RowCell>
      <SimpleTable.RowCell justify="end" gap="md">
        {canEdit && (
          <LinkButton size="sm" to={`/settings/account/api/auth-tokens/${token.id}/`}>
            {t('Edit')}
          </LinkButton>
        )}
        <Confirm
          onConfirm={() => onRemove(token)}
          message={
            onRemoveConfirmMessage ||
            t(
              'Are you sure you want to revoke %s token? It will not be usable anymore, and this cannot be undone.',
              tokenPreview(token.tokenLastCharacters)
            )
          }
        >
          <Button size="sm" icon={<IconDelete />}>
            {t('Revoke')}
          </Button>
        </Confirm>
      </SimpleTable.RowCell>
    </SimpleTable.Row>
  );
}

const ScopeList = styled('div')`
  font-family: ${p => p.theme.font.family.mono};
  font-size: ${p => p.theme.font.size.sm};
  max-width: 400px;
  overflow-wrap: anywhere;
`;
