import {GitHubIntegrationProviderFixture} from 'sentry-fixture/githubIntegrationProvider';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {OrganizationIntegrationsFixture} from 'sentry-fixture/organizationIntegrations';

import {IntegrationHealthAlert} from './integrationHealthAlert';
import {IntegrationHealthSummary} from './integrationHealthSummary';

const provider = GitHubIntegrationProviderFixture();
const integration = OrganizationIntegrationsFixture({
  id: '1',
  name: 'acme-labs',
  domainName: 'github.com/acme-labs',
  accountType: 'Organization',
  externalId: '123',
  provider: {
    ...OrganizationIntegrationsFixture().provider,
    key: 'github',
    slug: 'github',
    name: 'GitHub',
  },
});

const gitlab = GitHubIntegrationProviderFixture({key: 'gitlab', name: 'GitLab'});
const gitlabIntegration = {
  ...integration,
  domainName: 'gitlab.acme.example/acme-labs',
  externalId: `gitlab.acme.example:42-${integration.organizationId}`,
  provider: {...integration.provider, key: 'gitlab', slug: 'gitlab', name: 'GitLab'},
};

const props = {
  integration,
  provider,
  organization: OrganizationFixture({access: ['org:integrations']}),
  health: {
    integrationId: '1',
    requirement: 'access',
    reason: 'ip_allow_list',
    // The alert says how long ago these were, which would change the snapshot over time.
    firstFailedAt: null,
    lastFailedAt: null,
    lastSuccessAt: null,
  },
  checkStatus: undefined,
  onCheckAgain: () => {},
  onReconnectStart: () => {},
  onReconnected: () => {},
  onInstall: () => {},
};

describe('IntegrationHealthAlert', () => {
  describe.each([400, 900])('container width %s', viewport => {
    it.snapshot('not working', () => <IntegrationHealthAlert {...props} />, {viewport});

    it.snapshot(
      'may need an uninstall',
      () => (
        <IntegrationHealthAlert
          {...props}
          provider={gitlab}
          integration={gitlabIntegration}
          health={{...props.health, reason: 'configuration_error'}}
        />
      ),
      {viewport}
    );

    it.snapshot(
      'summary',
      () => (
        <IntegrationHealthSummary
          brokenIntegrations={[integration, {...integration, name: 'acme-mobile'}]}
          onSelectConfigurations={() => {}}
          provider={provider}
          totalCount={3}
        />
      ),
      {viewport}
    );

    it.snapshot(
      'checking',
      () => <IntegrationHealthAlert {...props} checkStatus="checking" />,
      {viewport}
    );

    it.snapshot(
      'working again',
      () => <IntegrationHealthAlert {...props} checkStatus="done" health={undefined} />,
      {viewport}
    );
  });
});
