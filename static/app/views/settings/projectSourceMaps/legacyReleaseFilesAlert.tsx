import {Alert} from '@sentry/scraps/alert';
import {ExternalLink} from '@sentry/scraps/link';

import {
  getSourceMapsDocLinks,
  projectPlatformToDocsMap,
} from 'sentry/components/events/interfaces/sourceMapsDebuggerModal';
import {tct} from 'sentry/locale';
import type {Project} from 'sentry/types/project';
import {defined} from 'sentry/utils/defined';

export function getSourceMapsDocsLink(project: Project): string {
  const platform =
    (defined(project.platform)
      ? projectPlatformToDocsMap[project.platform]
      : undefined) ?? 'javascript';
  return getSourceMapsDocLinks(platform).sourcemaps;
}

/**
 * Warns that source maps uploaded as individual release files, which the release file APIs
 * serve, are deprecated.
 */
export function LegacyReleaseFilesAlert({project}: {project: Project}) {
  return (
    <Alert.Container>
      <Alert variant="warning">
        {tct(
          'Source maps uploaded as release files are deprecated. Upload source maps with Debug IDs using [command] instead. [link:Read the docs]',
          {
            command: <code>sentry-cli sourcemaps upload</code>,
            link: <ExternalLink href={getSourceMapsDocsLink(project)} />,
          }
        )}
      </Alert>
    </Alert.Container>
  );
}
