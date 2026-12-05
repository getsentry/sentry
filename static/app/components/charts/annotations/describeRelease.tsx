import {t} from 'sentry/locale';
import type {Release} from 'sentry/types/release';
import {formatVersion} from 'sentry/utils/versions/formatVersion';

import type {AnnotationItem} from './types';

/**
 * The annotations list's text for a release, e.g. "Release 1.2.0" over
 * "Deployed to production". Releases that were never deployed get no
 * description.
 */
export function describeRelease(
  version: string,
  release?: Pick<Release, 'lastDeploy'>
): Pick<AnnotationItem, 'title' | 'description'> {
  return {
    title: t('Release %s', formatVersion(version)),
    description: release?.lastDeploy
      ? t('Deployed to %s', release.lastDeploy.environment)
      : undefined,
  };
}
