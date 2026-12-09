import type {Organization} from 'sentry/types/organization';
import {
  MODULE_FEATURE_MAP,
  MODULE_FEATURE_VISIBLE_MAP,
  MODULES_CONSIDERED_BETA,
  MODULES_CONSIDERED_NEW,
} from 'sentry/views/insights/settings';
import type {ModuleName} from 'sentry/views/insights/types';

export const isModuleEnabled = (module: ModuleName, organization: Organization) =>
  MODULE_FEATURE_MAP[module].every(f => organization.features.includes(f));

export const isModuleVisible = (module: ModuleName, organization: Organization) =>
  MODULE_FEATURE_VISIBLE_MAP[module].every(f => organization.features.includes(f));

export const isModuleConsideredNew = (module: ModuleName) =>
  MODULES_CONSIDERED_NEW.has(module);

export const isModuleInBeta = (module: ModuleName) => MODULES_CONSIDERED_BETA.has(module);

export {getModuleView} from './getModuleView';
