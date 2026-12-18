import type {ReactElement} from 'react';

import type {SelectValue} from '@sentry/scraps/select';

import {RegionFlag} from 'sentry/icons/regionFlag';
import {t} from 'sentry/locale';
import {ConfigStore} from 'sentry/stores/configStore';
import type {Organization} from 'sentry/types/organization';
import type {Cell, Locality} from 'sentry/types/system';

const LocalityDisplayName: Record<string, string> = {
  US: t('United States of America (US)'),
  US2: t('United States of America (US2)'),
  DE: t('European Union (EU)'),
};

const LocalityFlags: Partial<Record<string, ReactElement>> = {
  US: <RegionFlag region="us" />,
  US2: <RegionFlag region="us" />,
  DE: <RegionFlag region="eu" />,
};

interface LocalityData {
  displayName: string;
  name: string;
  url: string;
  flag?: ReactElement;
}

function getLocalityDisplayName(locality: Locality): string {
  return LocalityDisplayName[locality.name.toUpperCase()] ?? locality.name;
}

export function getLocalityDataFromOrganization(
  organization: Organization
): LocalityData | undefined {
  const {regionUrl} = organization.links;

  const localities = getLocalities();
  const locality = localities.find(value => {
    return value.url === regionUrl;
  });

  if (!locality) {
    return undefined;
  }

  return {
    displayName: getLocalityDisplayName(locality),
    flag: LocalityFlags[locality.name.toUpperCase()],
    name: locality.name,
    url: locality.url,
  };
}

/**
 * Get the customer facing list of localities that are available
 */
export function getLocalities(): Locality[] {
  return ConfigStore.get('localities') ?? [];
}

/**
 * Get the list of all cells available with a staff session.
 */
export function getCells(): Cell[] {
  return ConfigStore.get('cells') ?? [];
}

/**
 * Get a list of option objects {label: displayName, value: url}
 */
export function getLocalityUrlOptions(
  exclude: LocalityData[] = []
): Array<SelectValue<string>> {
  const localities = getLocalities();
  const excludedRegionNames = exclude.map(region => region.name);

  return localities
    .filter(locality => {
      if (excludedRegionNames.includes(locality.name)) {
        return false;
      }
      return true;
    })
    .map(locality => {
      const {url} = locality;
      return {
        value: url,
        label: getLocalityDisplayName(locality),
        leadingItems: LocalityFlags[locality.name.toUpperCase()],
      };
    });
}

interface LocalitySelectValue extends SelectValue<string> {
  url: string;
}

/**
 * Get a list of option objects with {label: displayName: value: locality.name}
 * for all the localities that are available for signups.
 */
export function getSignupLocalities(): LocalitySelectValue[] {
  const signupLocalities = ConfigStore.get('signupLocalities');
  const localities = getLocalities();

  return localities
    .filter(locality => signupLocalities.includes(locality.name))
    .map(locality => {
      return {
        value: locality.name,
        url: locality.url,
        label: getLocalityDisplayName(locality),
        leadingItems: LocalityFlags[locality.name.toUpperCase()],
      };
    });
}

export function shouldDisplayLocalities(): boolean {
  return getLocalities().length > 1;
}
