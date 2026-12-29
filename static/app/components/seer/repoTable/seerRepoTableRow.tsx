import type {ComponentProps} from 'react';
import {IconOpen} from '@sentry/icons/open';
import {useQueryClient} from '@tanstack/react-query';

import {Flex, Stack} from '@sentry/scraps/layout';
import {ExternalLink, Link} from '@sentry/scraps/link';
import {Switch} from '@sentry/scraps/switch';
import {Table} from '@sentry/scraps/table';
import {Text} from '@sentry/scraps/text';
import {toast} from '@sentry/scraps/toast';

import {getRepoStatusLabel} from 'sentry/components/repositories/getRepoStatusLabel';
import {repositoryWithSettingsApiOptions} from 'sentry/components/repositories/repositoryWithSettingsApiOptions';
import {useBulkUpdateRepositorySettings} from 'sentry/components/repositories/useBulkUpdateRepositorySettings';
import {t} from 'sentry/locale';
import {
  DEFAULT_CODE_REVIEW_TRIGGERS,
  RepositoryStatus,
  type RepositoryWithSettings,
} from 'sentry/types/integrations';
import type {CodeReviewTrigger} from 'sentry/types/seer';
import {ListItemSelectCheckbox} from 'sentry/utils/list/listItemSelectCheckbox';
import {useCanWriteSettings} from 'sentry/utils/seer/useCanWriteSettings';
import {useLocation} from 'sentry/utils/useLocation';
import {useOrganization} from 'sentry/utils/useOrganization';

interface Props extends Omit<ComponentProps<typeof Table.Row>, 'children'> {
  mutateRepositorySettings: ReturnType<typeof useBulkUpdateRepositorySettings>['mutate'];
  repository: RepositoryWithSettings;
}

export function SeerRepoTableRow({
  mutateRepositorySettings,
  repository,
  ...rowProps
}: Props) {
  const queryClient = useQueryClient();
  const organization = useOrganization();
  const location = useLocation();
  const canWrite = useCanWriteSettings();

  return (
    <Table.Row {...rowProps}>
      <Table.RowCell>
        <ListItemSelectCheckbox
          htmlPrefix="seer-repo-table-select"
          value={repository.id}
        />
      </Table.RowCell>
      <Table.RowCell>
        <Stack gap="xs">
          <Link
            to={{
              pathname: `/settings/${organization.slug}/seer/repos/${repository.id}/`,
              query: location.query,
            }}
          >
            <Flex align="center">
              <strong>{repository.name}</strong>
              {repository.status !== RepositoryStatus.ACTIVE && (
                <small> &mdash; {getRepoStatusLabel(repository)}</small>
              )}
            </Flex>
          </Link>
          <Flex align="center">
            {<small>{repository.provider.name}</small>}
            {repository.url && <span>&nbsp;&mdash;&nbsp;</span>}
            {repository.url && (
              <ExternalLink href={repository.url}>
                <Flex align="center" gap="xs">
                  <small>{repository.url.replace('https://', '')}</small>
                  <IconOpen size="xs" />
                </Flex>
              </ExternalLink>
            )}
          </Flex>
        </Stack>
      </Table.RowCell>
      <Table.RowCell justify="end">
        <Switch
          disabled={!canWrite}
          checked={repository.settings?.enabledCodeReview ?? false}
          onChange={e => {
            const queryKey = repositoryWithSettingsApiOptions(
              organization,
              repository.id
            ).queryKey;
            const optimisticData = {
              ...repository,
              settings: {
                codeReviewTriggers: DEFAULT_CODE_REVIEW_TRIGGERS,
                ...repository.settings,
                enabledCodeReview: e.target.checked,
              },
            };
            queryClient.setQueryData(queryKey, previous => ({
              json: optimisticData,
              headers: previous?.headers ?? {},
            }));
            toast.loading(t('Updating code review for %s', repository.name));
            mutateRepositorySettings(
              {
                codeReviewTriggers:
                  repository.settings?.codeReviewTriggers || DEFAULT_CODE_REVIEW_TRIGGERS,
                enabledCodeReview: e.target.checked,
                repositoryIds: [repository.id],
              },
              {
                onError: () => {
                  queryClient.setQueryData(queryKey, previous => ({
                    json: repository,
                    headers: previous?.headers ?? {},
                  }));
                  toast.error(t('Failed to update code review for %s', repository.name));
                },
                onSuccess: () => {
                  toast.success(t('Code review updated for %s', repository.name));
                },
                onSettled: () => {
                  queryClient.invalidateQueries({queryKey});
                },
              }
            );
          }}
        />
      </Table.RowCell>
      <Table.RowCell justify="end">
        <Text size="sm">
          {repository.settings?.codeReviewTriggers
            .toSorted()
            .map(triggerToLabel)
            .map((label, index, array) => (
              <div key={label}>
                {label}
                {index === array.length - 1 ? '' : ', '}
              </div>
            ))}
        </Text>
      </Table.RowCell>
    </Table.Row>
  );
}

function triggerToLabel(trigger: CodeReviewTrigger) {
  switch (trigger) {
    case 'on_new_commit':
      return t('On New Commit');
    case 'on_ready_for_review':
      return t('On Ready for Review');
    default:
      return trigger;
  }
}
