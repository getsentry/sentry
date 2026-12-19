import {updateOrganization} from 'sentry/actionCreators/organizations';
import type {Organization} from 'sentry/types/organization';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';

import {AvatarChooser} from './index';

interface OrganizationAvatarChooserProps {
  organization: Organization;
}

export function OrganizationAvatarChooser({
  organization,
}: OrganizationAvatarChooserProps) {
  return (
    <AvatarChooser
      type="organization"
      supportedTypes={['upload', 'letter_avatar']}
      endpoint={getApiUrl('/organizations/$organizationIdOrSlug/avatar/', {
        path: {organizationIdOrSlug: organization.slug},
      })}
      model={organization}
      // Updates the stores, so every avatar of the organization changes at once.
      onSave={updateOrganization}
      disabled={!organization.access.includes('org:write')}
    />
  );
}
