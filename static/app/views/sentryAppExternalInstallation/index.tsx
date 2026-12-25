import {useCallback, useEffect, useState} from 'react';
import {useLocation} from 'react-router';
import styled from '@emotion/styled';
import {useQuery} from '@tanstack/react-query';
import {useQueryState} from 'nuqs';

import {Alert} from '@sentry/scraps/alert';
import {OrganizationAvatar} from '@sentry/scraps/avatar';
import {Select} from '@sentry/scraps/select';
import {toast} from '@sentry/scraps/toast';

import {fetchOrganizations} from 'sentry/actionCreators/organizations';
import {installSentryApp} from 'sentry/actionCreators/sentryAppInstallations';
import {sentryAppApiOptions} from 'sentry/actionCreators/sentryApps';
import {FieldGroup} from 'sentry/components/forms/fieldGroup';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {SentryAppDetailsModal} from 'sentry/components/modals/sentryAppDetailsModal';
import {NarrowLayout} from 'sentry/components/narrowLayout';
import {t, tct} from 'sentry/locale';
import {ConfigStore} from 'sentry/stores/configStore';
import type {SentryApp, SentryAppInstallation} from 'sentry/types/integrations';
import type {Organization, OrganizationSummary} from 'sentry/types/organization';
import {generateOrgSlugUrl} from 'sentry/utils';
import {trackAnalytics} from 'sentry/utils/analytics';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {isSentryAppHiddenForOrg} from 'sentry/utils/integrationUtil';
import {OrganizationContext} from 'sentry/utils/organizationContext';
import {addQueryParamsToExistingUrl} from 'sentry/utils/queryString';
import {testableWindowLocation} from 'sentry/utils/testableWindowLocation';
import {useApi} from 'sentry/utils/useApi';
import {useParams} from 'sentry/utils/useParams';

// Page Layout
export default function SentryAppExternalInstallation() {
  return (
    <NarrowLayout>
      <Content>
        <h3>{t('Finish integration installation')}</h3>
        <SentryAppExternalInstallationContent />
      </Content>
    </NarrowLayout>
  );
}

// View Contents
function SentryAppExternalInstallationContent() {
  const params = useParams<{sentryAppSlug: string}>();
  const location = useLocation();
  const [state] = useQueryState('state');
  const api = useApi();
  // The selected organization fetched from org details
  const [organization, setOrganization] = useState<Organization>();
  // The selected organization's slug. Should be removed as we have the selected organization as well.
  const [selectedOrgSlug, setSelectedOrgSlug] = useState<string>();

  const [organizations, setOrganizations] = useState<OrganizationSummary[]>([]);
  const [orgsLoading, setOrgsLoading] = useState(true);
  const [isInstalled, setIsInstalled] = useState<boolean>();

  // Load data on mount.
  const {data: sentryApp, isPending: sentryAppLoading} = useQuery(
    sentryAppApiOptions({appSlug: params.sentryAppSlug})
  );

  useEffect(() => {
    async function loadOrgs() {
      try {
        const orgs = await fetchOrganizations(api);
        setOrganizations(orgs);
        setOrgsLoading(false);
      } catch (e) {
        setOrgsLoading(false);
        // Do nothing.
      }
    }
    loadOrgs();
  }, [api]);

  const onSelectOrg = useCallback(
    async (orgSlug: string) => {
      const customerDomain = ConfigStore.get('customerDomain');
      // redirect to the org if it's different than the org being selected
      if (customerDomain?.subdomain && orgSlug !== customerDomain?.subdomain) {
        const urlWithQuery = generateOrgSlugUrl(orgSlug) + location.search;
        testableWindowLocation.assign(urlWithQuery);
        return;
      }
      // otherwise proceed as normal
      setSelectedOrgSlug(orgSlug);

      try {
        const [org, installations]: [Organization, SentryAppInstallation[]] =
          await Promise.all([
            api.requestPromise(
              getApiUrl('/organizations/$organizationIdOrSlug/', {
                path: {organizationIdOrSlug: orgSlug},
              }),
              {query: {include_feature_flags: 1}}
            ),
            api.requestPromise(
              getApiUrl(
                '/organizations/$organizationIdOrSlug/sentry-app-installations/',
                {path: {organizationIdOrSlug: orgSlug}}
              )
            ),
          ]);
        const installed = installations
          .map(install => install.app.slug)
          .includes(params.sentryAppSlug);

        setOrganization(org);
        setSelectedOrgSlug(org.slug);
        setIsInstalled(installed);
      } catch (err) {
        toast.error(t('Failed to retrieve organization or integration details'));
      }
    },
    [
      api,
      params.sentryAppSlug,
      location.search,
      setOrganization,
      setSelectedOrgSlug,
      setIsInstalled,
    ]
  );

  useEffect(() => {
    // Skip if we have a selected org, or if there aren't any orgs loaded yet.
    if (selectedOrgSlug || organization || organizations.length < 1) {
      return;
    }
    if (organizations.length === 1) {
      // auto select the org if there is only one
      // oxlint-disable-next-line react/set-state-in-effect
      onSelectOrg(organizations[0]!.slug);
      return;
    }

    // now check the subdomain and use that org slug if it exists
    const customerDomain = ConfigStore.get('customerDomain');
    if (customerDomain?.subdomain) {
      onSelectOrg(customerDomain.subdomain);
    }
  }, [onSelectOrg, organization, organizations, selectedOrgSlug]);

  const onClose = useCallback(() => {
    // if we came from somewhere, go back there. Otherwise, back to the integrations page
    const newUrl = document.referrer || `/settings/${selectedOrgSlug}/integrations/`;
    testableWindowLocation.assign(newUrl);
  }, [selectedOrgSlug]);

  const disableInstall = useCallback(() => {
    if (!(sentryApp && selectedOrgSlug)) {
      return false;
    }
    return (
      isInstalled ||
      isSentryAppUnavailableForOrg(sentryApp, selectedOrgSlug) ||
      (organization !== undefined &&
        isSentryAppHiddenForOrg(sentryApp, organization, !!isInstalled))
    );
  }, [isInstalled, organization, selectedOrgSlug, sentryApp]);

  const onInstall = useCallback(async (): Promise<undefined | void> => {
    if (!organization || !sentryApp) {
      return undefined;
    }
    trackAnalytics('integrations.installation_start', {
      integration_type: 'sentry_app',
      integration: sentryApp.slug,
      is_scm: false,
      view: 'external_install',
      integration_status: sentryApp.status,
      organization,
    });

    const install = await installSentryApp(api, organization.slug, sentryApp);
    // installation is complete if the status is installed
    if (install.status === 'installed') {
      trackAnalytics('integrations.installation_complete', {
        integration_type: 'sentry_app',
        integration: sentryApp.slug,
        is_scm: false,
        view: 'external_install',
        integration_status: sentryApp.status,
        organization,
      });
    }

    if (sentryApp.redirectUrl) {
      const queryParams: Record<string, string | undefined> = {
        installationId: install.uuid,
        code: install.code,
        orgSlug: organization.slug,
      };
      if (state) {
        queryParams.state = state;
      }
      const redirectUrl = addQueryParamsToExistingUrl(sentryApp.redirectUrl, queryParams);
      return testableWindowLocation.assign(redirectUrl);
    }
    return onClose();
  }, [api, organization, sentryApp, onClose, state]);

  if (sentryAppLoading || orgsLoading || !sentryApp) {
    return <LoadingIndicator />;
  }

  return (
    <div>
      <OrgViewHolder>
        {isSingleOrg(organizations) ? (
          <SingleOrgView organizations={organizations} sentryApp={sentryApp} />
        ) : (
          <MultiOrgView
            onSelectOrg={onSelectOrg}
            organizations={organizations}
            selectedOrgSlug={selectedOrgSlug}
            sentryApp={sentryApp}
          />
        )}
      </OrgViewHolder>
      <CheckAndRenderError
        organization={organization}
        selectedOrgSlug={selectedOrgSlug}
        isInstalled={isInstalled}
        sentryApp={sentryApp}
      />
      {organization && (
        <OrganizationContext value={organization}>
          <SentryAppDetailsModal
            sentryApp={sentryApp}
            organization={organization}
            onInstall={onInstall}
            closeModal={onClose}
            isInstalled={disableInstall()}
          />
        </OrganizationContext>
      )}
    </div>
  );
}

type CheckAndRenderProps = {
  isInstalled: boolean | undefined;
  organization: Organization | undefined;
  selectedOrgSlug: string | undefined;
  sentryApp: SentryApp;
};

function CheckAndRenderError({
  organization,
  selectedOrgSlug,
  isInstalled,
  sentryApp,
}: CheckAndRenderProps) {
  if (selectedOrgSlug && organization && !hasAccess(organization)) {
    return (
      <Alert.Container>
        <Alert variant="danger">
          <p>
            {tct(
              `You do not have permission to install integrations in
        [organization]. Ask an organization owner or manager to
        visit this page to finish installing this integration.`,
              {organization: <strong>{organization.slug}</strong>}
            )}
          </p>
          <InstallLink>{generateOrgSlugUrl(selectedOrgSlug)}</InstallLink>
        </Alert>
      </Alert.Container>
    );
  }

  if (isInstalled && organization && sentryApp) {
    return (
      <Alert.Container>
        <Alert variant="danger">
          {tct('Integration [sentryAppName] already installed for [organization]', {
            organization: <strong>{organization.name}</strong>,
            sentryAppName: <strong>{sentryApp.name}</strong>,
          })}
        </Alert>
      </Alert.Container>
    );
  }

  if (isSentryAppUnavailableForOrg(sentryApp, selectedOrgSlug)) {
    // use the slug of the owner if we have it, otherwise use 'another organization'
    const ownerSlug = sentryApp?.owner?.slug ?? 'another organization';
    return (
      <Alert.Container>
        <Alert variant="danger">
          {tct(
            'Integration [sentryAppName] is an unpublished integration for [otherOrg]. An unpublished integration can only be installed on the organization which created it.',
            {
              sentryAppName: <strong>{sentryApp.name}</strong>,
              otherOrg: <strong>{ownerSlug}</strong>,
            }
          )}
        </Alert>
      </Alert.Container>
    );
  }

  if (organization && isSentryAppHiddenForOrg(sentryApp, organization, !!isInstalled)) {
    return (
      <Alert.Container>
        <Alert variant="danger">
          {tct('Integration [sentryAppName] is not available for [organization].', {
            sentryAppName: <strong>{sentryApp.name}</strong>,
            organization: <strong>{organization.slug}</strong>,
          })}
        </Alert>
      </Alert.Container>
    );
  }

  return null;
}

type SingleOrgProps = {organizations: OrganizationSummary[]; sentryApp: SentryApp};
function SingleOrgView({organizations, sentryApp}: SingleOrgProps) {
  const organizationName = organizations[0]!.name;
  return (
    <div>
      <p>
        {tct('You are installing [sentryAppName] for organization [organization]', {
          organization: <strong>{organizationName}</strong>,
          sentryAppName: <strong>{sentryApp.name}</strong>,
        })}
      </p>
    </div>
  );
}

type SelectOrgCallback = (slug: string) => void;

type MultiOrgProps = {
  onSelectOrg: SelectOrgCallback;
  organizations: OrganizationSummary[];
  selectedOrgSlug: string | undefined;
  sentryApp: SentryApp;
};
function MultiOrgView({
  onSelectOrg,
  organizations,
  selectedOrgSlug,
  sentryApp,
}: MultiOrgProps) {
  return (
    <div>
      <p>
        {tct(
          'Please pick a specific [organization:organization] to install [sentryAppName]',
          {organization: <strong />, sentryAppName: <strong>{sentryApp.name}</strong>}
        )}
      </p>
      <FieldGroup label={t('Organization')} inline={false} stacked required>
        <Select
          onChange={({value}) => onSelectOrg(value)}
          value={selectedOrgSlug ?? null}
          placeholder={t('Select an organization')}
          options={getOrganizationOptions(organizations)}
          data-test-id="org-select"
        />
      </FieldGroup>
    </div>
  );
}

const hasAccess = (org: Organization) => org.access.includes('org:integrations');

function isSingleOrg(organizations: OrganizationSummary[]): boolean {
  return organizations.length === 1;
}

function getOrganizationOptions(organizations: OrganizationSummary[]) {
  return organizations.map(org => ({
    value: org.slug,
    label: (
      <div key={org.slug}>
        <OrganizationAvatar organization={org} />
        <OrgNameHolder>{org.slug}</OrgNameHolder>
      </div>
    ),
  }));
}

function isSentryAppUnavailableForOrg(
  sentryApp: SentryApp,
  selectedOrgSlug: string | undefined
): boolean {
  if (!selectedOrgSlug) {
    return false;
  }
  // if the app is unpublished for a different org
  return sentryApp?.owner?.slug !== selectedOrgSlug && sentryApp.status === 'unpublished';
}

const InstallLink = styled('pre')`
  margin-bottom: 0;
  background: #fbe3e1;
`;

const OrgNameHolder = styled('span')`
  margin-left: 5px;
`;

const Content = styled('div')`
  margin-bottom: 40px;
`;

const OrgViewHolder = styled('div')`
  margin-bottom: 20px;
`;
