import {t, tn} from 'sentry/locale';
import type {Release} from 'sentry/types/release';
import {formatVersion} from 'sentry/utils/versions/formatVersion';

type ReleaseDetails = Pick<
  Release,
  'authors' | 'commitCount' | 'dateReleased' | 'lastDeploy'
>;

/**
 * A one-line description of a release for the annotations list, e.g.
 * "Release '1.2.0' deployed to production: 4 commits by 1 author". Without
 * details it falls back to the version alone.
 */
export function describeRelease(version: string, release?: ReleaseDetails): string {
  const shortVersion = formatVersion(version);

  if (!release) {
    return t("Release '%s'", shortVersion);
  }

  const event = describeReleaseEvent(shortVersion, release);

  if (!release.commitCount) {
    return event;
  }

  const commits = tn('%s commit', '%s commits', release.commitCount);
  const authorCount = release.authors.length;
  const changes = authorCount
    ? t('%s by %s', commits, tn('%s author', '%s authors', authorCount))
    : commits;

  return t('%s: %s', event, changes);
}

function describeReleaseEvent(shortVersion: string, release: ReleaseDetails): string {
  if (release.lastDeploy) {
    return t("Release '%s' deployed to %s", shortVersion, release.lastDeploy.environment);
  }
  if (release.dateReleased) {
    return t("Release '%s' finalized", shortVersion);
  }
  return t("Release '%s' created", shortVersion);
}
