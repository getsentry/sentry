import {Alert} from '@sentry/scraps/alert';
import {DateTime} from '@sentry/scraps/dateTime';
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
  return `${baseUrl}/sourcemaps/migrate-from-legacy-source-maps/`;
}

function getRemovalDate(deprecationDate: string | undefined): string | undefined {
  if (!deprecationDate) {
    return undefined;
  }
  return Number.isNaN(Date.parse(deprecationDate)) ? undefined : deprecationDate;
}

interface Props {
  /**
   * The X-Sentry-Deprecation-Date header of a release file endpoint response. Self-hosted
   * Sentry doesn't send it.
   */
  deprecationDate: string | undefined;
  project: Project;
}

/**
 * Warns that source maps uploaded as individual release files, which the release file APIs
 * serve, are deprecated.
 */
export function LegacyReleaseFilesAlert({deprecationDate, project}: Props) {
  const removalDate = getRemovalDate(deprecationDate);
  const command = <code>sentry sourcemap upload</code>;
  const link = <ExternalLink href={getMigrationGuideLink(project)} />;

  return (
    <Alert.Container>
      <Alert variant="warning">
        {removalDate
          ? tct(
              'Source maps uploaded as release files are deprecated and will be removed on [date]. Upload source maps with Debug IDs using [command] instead. [link:Read the migration guide]',
              {
                // The date is a UTC midnight, so show that day in every timezone
                date: (
                  <DateTime
                    date={removalDate}
                    mode="date"
                    year="always"
                    timezone="UTC"
                    showTimezone={false}
                  />
                ),
                command,
                link,
              }
            )
          : tct(
              'Source maps uploaded as release files are deprecated and will be removed. Upload source maps with Debug IDs using [command] instead. [link:Read the migration guide]',
              {command, link}
            )}
      </Alert>
    </Alert.Container>
  );
}
