import {useEffect} from 'react';
import {useNavigate} from 'react-router';
import {useStore} from 'zustand';

import {ConfigStore} from 'sentry/stores/configStore';

interface UseSingleOrganizationLoginOptions {
  organizationSlug: string | undefined;
  singleOrganizationSlug: string | undefined;
}

export function useSingleOrganizationLogin({
  organizationSlug,
  singleOrganizationSlug,
}: UseSingleOrganizationLoginOptions) {
  const navigate = useNavigate();
  const isSingleOrganization = useStore(ConfigStore, state => state.singleOrganization);

  useEffect(() => {
    if (!isSingleOrganization || !singleOrganizationSlug) {
      return;
    }

    if (organizationSlug === singleOrganizationSlug) {
      return;
    }

    navigate(
      {pathname: `/auth/login/${encodeURIComponent(singleOrganizationSlug)}/`},
      {replace: true}
    );
  }, [isSingleOrganization, navigate, organizationSlug, singleOrganizationSlug]);

  return isSingleOrganization;
}
