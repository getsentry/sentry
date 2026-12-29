import {useOrganization} from 'sentry/utils/useOrganization';

export const useInsightsEap = (): boolean => {
  const organization = useOrganization();
  return organization.features.includes('insights-modules-use-eap');
};
