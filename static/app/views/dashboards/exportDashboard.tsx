import cloneDeep from 'lodash/cloneDeep';

import {toast} from '@sentry/scraps/toast';

import {downloadObjectAsJson} from 'sentry/utils/downloadObjectAsJson';

import type {DashboardDetails} from './types';

type ExcludedProperties = 'createdBy' | 'dateCreated' | 'id' | 'dashboardId' | 'widgetId';

type ExportedDashboard = Omit<DashboardDetails, ExcludedProperties>;

const EXPORTED_PROPERTIES = [
  'title',
  'filters',
  'projects',
  'widgets',
  'environment',
] as const satisfies ReadonlyArray<keyof ExportedDashboard>;

export async function exportDashboard() {
  try {
    const structure = {base_url: null, dashboard_id: null, org_slug: null};

    const params = getAPIParams(structure);
    const apiUrl = `https://${params.base_url}/api/0/organizations/${params.org_slug}/dashboards/${params.dashboard_id}/`;
    const response = await fetch(apiUrl);
    const jsonData = await response.json();
    const normalized = normalizeData(jsonData);
    normalized.projects = [];

    downloadObjectAsJson(normalized, cleanTitle(normalized.title));
  } catch (error) {
    toast.error(
      'Could not export dashboard. Please wait or try again with a different dashboard'
    );
  }
}

function getAPIParams(structure: any) {
  const url = window.location.href;
  const regex = {
    base_url: /(\/\/)(.*?)(\/)/,
    dashboard_id: /(dashboard\/)(.*?)(\/)/,
    org_slug: /(\/\/)(.+?)(?=\.)/,
  };

  for (const [attr, pattern] of Object.entries(regex)) {
    const match = url.match(pattern);
    if (match?.length) {
      structure[attr] = match.length >= 3 ? match[2] : null;
    }
  }

  return structure;
}

function copyProperty<K extends keyof ExportedDashboard>(
  payload: Pick<ExportedDashboard, K>,
  source: Pick<ExportedDashboard, K>,
  property: K
) {
  payload[property] = source[property];
}

function normalizeData(source: DashboardDetails): ExportedDashboard {
  const payload: Pick<ExportedDashboard, (typeof EXPORTED_PROPERTIES)[number]> = {
    title: '',
    filters: {},
    projects: [],
    widgets: [],
    environment: [],
  };

  for (const property of EXPORTED_PROPERTIES) {
    if (property in source) {
      // if there is a nested object with properties that should be deleted
      if (property === 'widgets') {
        // get the object properties so that we can loop through them
        const type = getPropertyStructure(property);
        payload[property] = normalizeNestedObject(source[property], type);
      } else {
        copyProperty(payload, source, property);
      }
    }
  }

  return payload;
}

function normalizeNestedObject(object: any, structure: any) {
  const nestedObjectArray: any[] = [];

  for (const index in object) {
    const nestedObject = cloneDeep(structure);

    for (const property in structure) {
      if (property in object[index]) {
        let data: any[] = [];

        if (['queries'].includes(property)) {
          // get the object properties so that we can loop through them
          const type = getPropertyStructure(property);
          data = normalizeNestedObject(object[index][property], type);
        } else {
          data = object[index][property];
        }

        nestedObject[property] = data;
      }
    }

    nestedObjectArray.push(nestedObject);
  }

  return nestedObjectArray;
}

function getPropertyStructure(property: any) {
  let structure = {};

  switch (property) {
    case 'widgets':
      structure = {
        title: '',
        description: '',
        interval: '',
        queries: [],
        displayType: '',
        widgetType: '',
        layout: [],
      };
      break;
    case 'queries':
      structure = {
        aggregates: [],
        columns: [],
        conditions: [],
        name: '',
        orderby: '',
        fieldAliases: [],
        fields: [],
      };
      break;
    default:
      structure = {};
  }

  return structure;
}

function cleanTitle(title: any) {
  const regex = /[^a-z0-9]/gi;
  const formattedTitle = title.replace(regex, '-');
  const date = new Date();
  return `${formattedTitle}-${date.toISOString()}`;
}
