import {Alert} from '@sentry/scraps/alert';
import {ExternalLink} from '@sentry/scraps/link';

import {
  getSourceMapsDocLinks,
  projectPlatformToDocsMap,
} from 'sentry/components/events/interfaces/sourceMapsDebuggerModal';
import {tct} from 'sentry/locale';
import type {Project} from 'sentry/types/project';
import {defined} from 'sentry/utils/defined';

const JAVASCRIPT_DOCS_URL = 'https://docs.sentry.io/platforms/javascript';

function getDocsPlatform(project: Project): string {
  return (
    (defined(project.platform)
      ? projectPlatformToDocsMap[project.platform]
      : undefined) ?? 'javascript'
  );
}

export function getSourceMapsDocsLink(project: Project): string {
  return getSourceMapsDocLinks(getDocsPlatform(project)).sourcemaps;
}

function getMigrationGuideLink(project: Project): string {
  const platform = getDocsPlatform(project);
  // React Native has its own source maps docs, which don't include the migration guide
  const baseUrl =
    platform === 'javascript' || platform === 'react-native'
      ? JAVASCRIPT_DOCS_URL
      : `${JAVASCRIPT_DOCS_URL}/guides/${platform}`;
  return `${baseUrl}/sourcemaps/troubleshooting_js/migrate-from-release-files/`;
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
          'Source maps uploaded as release files are deprecated. Upload source maps with Debug IDs using [command] instead. [link:Read the migration guide]',
          {
            command: <code>sentry-cli sourcemaps upload</code>,
            link: <ExternalLink href={getMigrationGuideLink(project)} />,
          }
        )}
      </Alert>
    </Alert.Container>
  );
}
