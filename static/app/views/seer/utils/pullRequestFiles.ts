import {DiffFileType, type FilePatch} from 'sentry/components/events/autofix/types';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {isValidUrl} from 'sentry/utils/string/isValidUrl';
import type {
  RepositoryPullRequestFile,
  RepositoryPullRequestFilesResponse,
} from 'sentry/views/seerWorkflows/overview/types';

import {parseRepositoryFilePatch} from './filePatch';

/** Files open by default until together they show this many lines. */
const MAX_EXPANDED_LINES = 400;

export interface PullRequestFile {
  defaultExpanded: boolean;
  patch: FilePatch;
  previousPath: string | null;
  fileUrl?: string;
}

export function toPullRequestFiles(
  files: RepositoryPullRequestFile[],
  baseUrl?: string
): PullRequestFile[] {
  let remainingLines = MAX_EXPANDED_LINES;
  return files.map(file => {
    const patch = {
      ...parseRepositoryFilePatch(file),
      // `FileDiffViewer` replaces the lines of a deleted file with a notice.
      type: DiffFileType.MODIFIED,
    };
    const lineCount = patch.hunks.reduce((count, hunk) => count + hunk.lines.length, 0);
    const defaultExpanded = lineCount <= remainingLines;
    if (defaultExpanded) {
      remainingLines -= lineCount;
    }
    const fileUrl =
      baseUrl && file.status !== 'removed'
        ? `${baseUrl}/${file.path.split('/').map(encodeURIComponent).join('/')}`
        : undefined;
    return {patch, defaultExpanded, fileUrl, previousPath: file.previousPath};
  });
}

export function getPullRequestFilesBaseUrl(
  pullRequestUrl: string | null,
  headSha: string | null | undefined
): string | undefined {
  if (!pullRequestUrl || !headSha || !isValidUrl(pullRequestUrl)) {
    return undefined;
  }
  return pullRequestUrl.replace(/([^/]+)\/\d+$/, (_match, pullRequestSegment) =>
    pullRequestSegment === 'pull-requests' ? `src/${headSha}` : `blob/${headSha}`
  );
}

export function pullRequestFilesApiOptions(
  orgSlug: string,
  repo: string,
  number: string | number | null,
  url: string | null | undefined
) {
  return apiOptions.as<RepositoryPullRequestFilesResponse>()(
    '/organizations/$organizationIdOrSlug/repos/pull-request-files/',
    {
      path: {organizationIdOrSlug: orgSlug},
      query: {repo, number, url: url ?? undefined},
      staleTime: 60_000,
    }
  );
}
