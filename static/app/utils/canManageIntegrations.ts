import {hasEveryAccess} from 'sentry/components/acl/access';
import type {Organization} from 'sentry/types/organization';

import {isActiveSuperuser} from './isActiveSuperuser';

export const canManageIntegrations = (organization: Organization): boolean =>
  isActiveSuperuser() || hasEveryAccess(['org:integrations'], {organization});
