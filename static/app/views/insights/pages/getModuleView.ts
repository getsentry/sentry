import type {ModuleName} from 'sentry/views/insights/types';

import {DOMAIN_VIEW_MODULES} from './settings';
import type {DomainView} from './useFilters';

export const getModuleView = (module: ModuleName): DomainView => {
  if (DOMAIN_VIEW_MODULES.backend.includes(module)) {
    return 'backend';
  }
  if (DOMAIN_VIEW_MODULES.frontend.includes(module)) {
    return 'frontend';
  }
  if (DOMAIN_VIEW_MODULES.mobile.includes(module)) {
    return 'mobile';
  }
  if (DOMAIN_VIEW_MODULES['ai-agents'].includes(module)) {
    return 'ai-agents';
  }
  if (DOMAIN_VIEW_MODULES.mcp.includes(module)) {
    return 'mcp';
  }
  return 'backend';
};
