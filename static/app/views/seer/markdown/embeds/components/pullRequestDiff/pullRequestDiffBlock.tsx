import {useMemo, useState} from 'react';
import {IconPullRequest} from '@sentry/icons/pullRequest';
import {useQuery} from '@tanstack/react-query';

import {Button} from '@sentry/scraps/button';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import type {FilePatch} from 'sentry/components/events/autofix/types';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {t, tn} from 'sentry/locale';
import type {PullRequestFileChangeType} from 'sentry/types/integrations';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {useOrganization} from 'sentry/utils/useOrganization';
import {SeerEmbedBlock} from 'sentry/views/seer/markdown/embeds/components/seerEmbedBlock';
import type {EmbedOutput} from 'sentry/views/seer/markdown/embeds/utils';
import {FileDiffViewer} from 'sentry/views/seerExplorer/components/fileDiffViewer';
import {parseFilePatch} from 'sentry/views/seerWorkflows/overview/filePatch';

import {getPullRequestTitle} from './pullRequestTitle';

/** Files shown before the "Show more" button. */
const INITIAL_FILE_COUNT = 10;

/** Files open by default until together they show this many lines. */
const MAX_EXPANDED_LINES = 400;

interface RepositoryPullRequestFile {
  patch: string | null;
  path: string;
  previousPath: string | null;
  status: string;
}

interface RepositoryPullRequestFilesResponse {
  files: RepositoryPullRequestFile[];
  headSha: string | null;
}

const CHANGE_TYPE_BY_STATUS: Record<string, PullRequestFileChangeType> = {
  added: 'ADDED',
  removed: 'DELETED',
  renamed: 'RENAMED',
};

interface PullRequestFile {
  defaultExpanded: boolean;
  patch: FilePatch;
  previousPath: string | null;
}

function toPullRequestFiles(files: RepositoryPullRequestFile[]): PullRequestFile[] {
  let remainingLines = MAX_EXPANDED_LINES;
  return files.map(file => {
    const patch = parseFilePatch({
      path: file.path,
      patch: file.patch,
      changeType: CHANGE_TYPE_BY_STATUS[file.status] ?? 'MODIFIED',
    });
    const lineCount = patch.hunks.reduce((count, hunk) => count + hunk.lines.length, 0);
    const defaultExpanded = lineCount <= remainingLines;
    if (defaultExpanded) {
      remainingLines -= lineCount;
    }
    return {patch, defaultExpanded, previousPath: file.previousPath};
  });
}

/** A file the provider sends no lines for: renamed only, binary, or too large. */
function FileWithoutLines({patch, previousPath}: PullRequestFile) {
  return (
    <Container borderColor="primary" radius="md" background="secondary" padding="md xl">
      <Flex gap="md" justify="between" wrap="wrap">
        <Text size="sm" monospace>
          {patch.path}
        </Text>
        <Text size="sm" variant="muted">
          {previousPath ? t('Renamed from %s', previousPath) : t('No diff available')}
        </Text>
      </Flex>
    </Container>
  );
}

function PullRequestFiles({files}: {files: PullRequestFile[]}) {
  const [showAll, setShowAll] = useState(false);
  const hiddenCount = showAll ? 0 : Math.max(0, files.length - INITIAL_FILE_COUNT);

  return (
    <Stack gap="md">
      {files
        .slice(0, files.length - hiddenCount)
        .map(file =>
          file.patch.hunks.length > 0 ? (
            <FileDiffViewer
              key={file.patch.path}
              patch={file.patch}
              showBorder
              collapsible
              defaultExpanded={file.defaultExpanded}
            />
          ) : (
            <FileWithoutLines key={file.patch.path} {...file} />
          )
        )}
      {hiddenCount > 0 && (
        <Flex justify="center">
          <Button size="xs" variant="transparent" onClick={() => setShowAll(true)}>
            {tn('Show %s more file', 'Show %s more files', hiddenCount)}
          </Button>
        </Flex>
      )}
    </Stack>
  );
}

function getErrorMessage(error: Error, repo: string): string {
  if (error instanceof RequestError && error.status === 404) {
    return t(
      "Couldn't find this pull request. Check that %s is connected to your organization.",
      repo
    );
  }
  return t("Couldn't load the diff of this pull request. Reload the page to try again.");
}

export function PullRequestDiffBlock({
  repo,
  number,
  url,
}: EmbedOutput<'pullRequestDiff'>) {
  const organization = useOrganization();
  const {data, error, isPending} = useQuery(
    apiOptions.as<RepositoryPullRequestFilesResponse>()(
      '/organizations/$organizationIdOrSlug/repos/pull-request-files/',
      {
        path: {organizationIdOrSlug: organization.slug},
        query: {repo, number},
        staleTime: 60_000,
      }
    )
  );
  const files = useMemo(() => toPullRequestFiles(data?.files ?? []), [data]);
  const link = url
    ? {href: url, icon: IconPullRequest, linkLabel: t('View Pull Request')}
    : {};

  return (
    <SeerEmbedBlock
      badge={
        files.length > 0 && (
          <Flex gap="sm">
            <Text size="sm" variant="muted">
              {tn('%s file', '%s files', files.length)}
            </Text>
            <Text size="sm" monospace variant="success">
              +{files.reduce((count, file) => count + file.patch.added, 0)}
            </Text>
            <Text size="sm" monospace variant="danger">
              -{files.reduce((count, file) => count + file.patch.removed, 0)}
            </Text>
          </Flex>
        )
      }
      testId="seer-pull-request-diff-embed"
      title={getPullRequestTitle({repo, number})}
      {...link}
    >
      {isPending ? (
        <Flex justify="center" padding="md">
          <LoadingIndicator mini />
        </Flex>
      ) : error ? (
        <Text variant="muted">{getErrorMessage(error, repo)}</Text>
      ) : files.length > 0 ? (
        <PullRequestFiles files={files} />
      ) : (
        <Text variant="muted">{t('No diff available')}</Text>
      )}
    </SeerEmbedBlock>
  );
}
