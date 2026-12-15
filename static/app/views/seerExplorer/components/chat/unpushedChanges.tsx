import {useEffect} from 'react';
import {useQuery} from '@tanstack/react-query';

import {MessageRow} from '@sentry/scraps/chat';
import {Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {useOrganization} from 'sentry/utils/useOrganization';
import {FileDiffViewer} from 'sentry/views/seerExplorer/components/fileDiffViewer';
import type {ExplorerFilePatch, SeerExplorerRunId} from 'sentry/views/seerExplorer/types';

const MAX_AUTO_EXPANDED_DIFF_LINES = 30;

interface SeerExplorerDiffResponse {
  expired: boolean;
  file_patches: ExplorerFilePatch[];
}

export function UnpushedChanges({
  runId,
  onLoad,
}: {
  runId: SeerExplorerRunId;
  onLoad?: () => void;
}) {
  const organization = useOrganization();
  const {data} = useQuery({
    ...apiOptions.as<SeerExplorerDiffResponse>()(
      '/organizations/$organizationIdOrSlug/seer/explorer-chat/$runId/diff/',
      {
        path: {organizationIdOrSlug: organization.slug, runId: String(runId)},
        staleTime: Infinity,
      }
    ),
    gcTime: 0,
  });

  useEffect(() => {
    if (data) {
      onLoad?.();
    }
  }, [data, onLoad]);

  if (data?.expired) {
    return (
      <MessageRow from="assistant" density="compact">
        <Text variant="muted" size="sm">
          {t("This chat's sandbox has expired, so any unpushed changes are gone.")}
        </Text>
      </MessageRow>
    );
  }
  if (!data?.file_patches.length) {
    return null;
  }

  const patches = data.file_patches;
  const lineCount = patches
    .flatMap(({patch}) => patch.hunks)
    .reduce((total, hunk) => total + hunk.lines.length, 0);
  const hasMultipleRepos = new Set(patches.map(patch => patch.repo_name)).size > 1;

  return (
    <MessageRow from="assistant" density="compact">
      <Stack gap="md" width="100%" minWidth="0">
        <Text bold>{t('Unpushed changes')}</Text>
        {patches.map(({patch, repo_name}) => (
          <FileDiffViewer
            key={`${repo_name}:${patch.path}`}
            patch={patch}
            repoName={hasMultipleRepos ? repo_name : undefined}
            showBorder
            collapsible
            defaultExpanded={lineCount <= MAX_AUTO_EXPANDED_DIFF_LINES}
          />
        ))}
      </Stack>
    </MessageRow>
  );
}
