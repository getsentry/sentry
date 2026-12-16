import {useTheme} from '@emotion/react';
import styled from '@emotion/styled';
import {IconEllipsis} from '@sentry/icons/ellipsis';
import {IconOpen} from '@sentry/icons/open';

import {DropdownMenu} from '@sentry/scraps/dropdownMenu';
import {ExternalLink} from '@sentry/scraps/link';
import {useModal} from '@sentry/scraps/modal/store';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {Table, type TableColumnConfig} from '@sentry/scraps/table';
import {toast} from '@sentry/scraps/toast';

import {TimeSince} from 'sentry/components/timeSince';
import {t} from 'sentry/locale';
import type {CodeOwner, CodeownersFile} from 'sentry/types/integrations';
import type {Project} from 'sentry/types/project';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {getCodeOwnerIcon} from 'sentry/utils/integrationUtil';
import {useApi} from 'sentry/utils/useApi';
import {useOrganization} from 'sentry/utils/useOrganization';

import {modalCss, ViewCodeOwnerModal} from './viewCodeOwnerModal';

const CODEOWNER_COLUMNS: TableColumnConfig[] = [
  {key: 'codeowners', width: '1fr'},
  {key: 'stackRoot', width: '1fr'},
  {key: 'sourceRoot', width: '1fr'},
  {key: 'lastSynced', width: 'auto'},
  {key: 'file', width: 'min-content'},
  {key: 'actions', width: 'min-content'},
];

interface CodeOwnerFileTableProps {
  codeowners: CodeOwner[];
  disabled: boolean;
  onDelete: (data: CodeOwner) => void;
  onUpdate: (data: CodeOwner) => void;
  project: Project;
}

/**
 * A list of codeowner files being used for this project
 * If you're looking for ownership rules table see `OwnershipRulesTable`
 */
export function CodeOwnerFileTable({
  codeowners,
  project,
  onUpdate,
  onDelete,
  disabled,
}: CodeOwnerFileTableProps) {
  const {openModal} = useModal();

  const api = useApi();
  const theme = useTheme();
  const organization = useOrganization();

  // Do we need an empty state instead?
  if (codeowners.length === 0) {
    return null;
  }

  const handleView = (codeowner: CodeOwner) => () => {
    // Open modal with codeowner file
    openModal(deps => <ViewCodeOwnerModal {...deps} codeowner={codeowner} />, {
      modalCss: modalCss(theme),
    });
  };

  const handleSync = (codeowner: CodeOwner) => async () => {
    try {
      const codeownerFile: CodeownersFile = await api.requestPromise(
        getApiUrl(
          '/organizations/$organizationIdOrSlug/code-mappings/$configId/codeowners/',
          {
            path: {
              organizationIdOrSlug: organization.slug,
              configId: codeowner.codeMappingId,
            },
          }
        ),
        {method: 'GET'}
      );

      const data = await api.requestPromise(
        getApiUrl(
          '/projects/$organizationIdOrSlug/$projectIdOrSlug/codeowners/$codeownersId/',
          {
            path: {
              organizationIdOrSlug: organization.slug,
              projectIdOrSlug: project.slug,
              codeownersId: codeowner.id,
            },
          }
        ),
        {method: 'PUT', data: {raw: codeownerFile.raw}}
      );
      onUpdate({...codeowner, ...data});
      toast.success(t('CODEOWNERS file sync successful.'));
    } catch (_err) {
      toast.error(t('An error occurred trying to sync CODEOWNERS file.'));
    }
  };

  const handleDelete = (codeowner: CodeOwner) => async () => {
    try {
      await api.requestPromise(
        getApiUrl(
          '/projects/$organizationIdOrSlug/$projectIdOrSlug/codeowners/$codeownersId/',
          {
            path: {
              organizationIdOrSlug: organization.slug,
              projectIdOrSlug: project.slug,
              codeownersId: codeowner.id,
            },
          }
        ),
        {method: 'DELETE'}
      );
      onDelete(codeowner);
      toast.success(t('Deletion successful'));
    } catch {
      // no 4xx errors should happen on delete
      toast.error(t('An error occurred'));
    }
  };

  return (
    <StyledSimpleTable
      columns={CODEOWNER_COLUMNS}
      header={
        <Table.HeaderRow>
          <Table.HeaderCell>{t('codeowners')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Stack Trace Root')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Source Code Root')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Last Synced')}</Table.HeaderCell>
          <Table.HeaderCell>{t('File')}</Table.HeaderCell>
          <Table.HeaderCell />
        </Table.HeaderRow>
      }
    >
      {codeowners.map(codeowner => (
        <Table.Row key={codeowner.id}>
          <Table.RowCell gap="md">
            {getCodeOwnerIcon(codeowner.provider)}
            {codeowner.codeMapping?.repoName}
          </Table.RowCell>
          <Table.RowCell gap="md">
            <code>{codeowner.codeMapping?.stackRoot}</code>
          </Table.RowCell>
          <Table.RowCell gap="md">
            <code>{codeowner.codeMapping?.sourceRoot}</code>
          </Table.RowCell>
          <Table.RowCell gap="md">
            <TimeSince date={codeowner.dateSynced ?? codeowner.dateUpdated} />
          </Table.RowCell>
          <Table.RowCell gap="md">
            {codeowner.codeOwnersUrl === 'unknown' ? null : (
              <StyledExternalLink href={codeowner.codeOwnersUrl}>
                <IconOpen size="xs" />
                {t(
                  'View in %s',
                  codeowner.codeMapping?.provider?.name ?? codeowner.provider
                )}
              </StyledExternalLink>
            )}
          </Table.RowCell>
          <Table.RowCell gap="md">
            <DropdownMenu
              items={[
                {key: 'view', label: t('View'), onAction: handleView(codeowner)},
                {key: 'sync', label: t('Sync'), onAction: handleSync(codeowner)},
                {
                  key: 'delete',
                  label: t('Delete'),
                  priority: 'danger',
                  onAction: handleDelete(codeowner),
                },
              ]}
              position="bottom-end"
              strategy="fixed"
              trigger={triggerProps => (
                <OverlayTrigger.IconButton
                  {...triggerProps}
                  aria-label={t('Actions')}
                  size="xs"
                  icon={<IconEllipsis />}
                  disabled={disabled}
                />
              )}
              disabledKeys={disabled ? ['sync', 'delete'] : []}
            />
          </Table.RowCell>
        </Table.Row>
      ))}
    </StyledSimpleTable>
  );
}

const StyledSimpleTable = styled(Table)`
  overflow: auto;
  white-space: nowrap;
`;

const StyledExternalLink = styled(ExternalLink)`
  display: flex;
  align-items: center;
  gap: ${p => p.theme.space.md};
`;
