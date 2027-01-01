import {GitHubIntegrationProviderFixture} from 'sentry-fixture/githubIntegrationProvider';
import {OrganizationIntegrationsFixture} from 'sentry-fixture/organizationIntegrations';

import {getIntegrationProblem} from './getIntegrationProblem';

describe('getIntegrationProblem', () => {
  const github = GitHubIntegrationProviderFixture();
  const gitlab = GitHubIntegrationProviderFixture({key: 'gitlab', name: 'GitLab'});
  const perforce = GitHubIntegrationProviderFixture({key: 'perforce', name: 'Perforce'});

  const integration = OrganizationIntegrationsFixture({
    name: 'acme-labs',
    domainName: 'github.com/acme-labs',
    accountType: 'Organization',
    externalId: '123',
    provider: {
      ...OrganizationIntegrationsFixture().provider,
      key: 'github',
      name: 'GitHub',
    },
  });

  it('sends a personal GitHub account to its installation, which has no allow list', () => {
    const problem = getIntegrationProblem(
      'ip_allow_list',
      {...integration, accountType: 'User'},
      github
    );

    expect(problem.fix).toEqual({
      type: 'external',
      label: 'Open GitHub settings',
      url: 'https://github.com/settings/installations/123',
    });
  });

  it('names the server that does not respond', () => {
    const problem = getIntegrationProblem(
      'host_unreachable',
      {...integration, domainName: 'https://gitlab.acme.example/acme'},
      gitlab
    );

    expect(problem.title).toBe("Sentry can't reach gitlab.acme.example");
    expect(problem.showIpAddresses).toBe(true);
  });

  it.each([
    [github, {type: 'external'}, "GitHub refused Sentry's request"],
    [gitlab, {type: 'install'}, "Sentry's GitLab login no longer works"],
    [perforce, {type: 'configure'}, "Sentry's Perforce login no longer works"],
  ])(
    'offers the fix that $name supports when access is refused',
    (provider, fix, title) => {
      const problem = getIntegrationProblem('unauthorized', integration, provider);

      expect(problem.title).toBe(title);
      expect(problem.fix).toMatchObject(fix);
      expect(problem.showUninstallWarning).toBeFalsy();
    }
  );

  it('asks for an uninstall when GitLab cannot be reconnected in place', () => {
    const gitlabIntegration = {
      ...integration,
      organizationId: 7,
      provider: {...integration.provider, key: 'gitlab'},
    };

    for (const reason of ['identity_not_valid', 'configuration_error']) {
      const legacy = getIntegrationProblem(
        reason,
        {...gitlabIntegration, externalId: 'gitlab.acme.example:42'},
        gitlab
      );
      expect(legacy.solution).toMatch(/^Uninstall this installation/);
      expect(legacy.showUninstallWarning).toBe(true);
      expect(legacy.fix).toBeUndefined();

      const current = getIntegrationProblem(
        reason,
        {...gitlabIntegration, externalId: 'gitlab.acme.example:42-7'},
        gitlab
      );
      expect(current.solution).toMatch(
        /Enter the same group as before, and turn on Include Subgroups if it was on/
      );
      expect(current.fix?.type).toBe('install');
    }
  });

  it('sends a wrong GitHub Enterprise address to the install flow, not to that address', () => {
    const problem = getIntegrationProblem(
      'configuration_error',
      integration,
      GitHubIntegrationProviderFixture({
        key: 'github_enterprise',
        name: 'GitHub Enterprise',
      })
    );

    expect(problem.fix).toEqual({
      type: 'install',
      label: 'Set up GitHub Enterprise again',
    });
  });

  it('lets a changed GitHub Enterprise key be replaced', () => {
    const problem = getIntegrationProblem(
      'unauthorized',
      integration,
      GitHubIntegrationProviderFixture({
        key: 'github_enterprise',
        name: 'GitHub Enterprise',
      })
    );

    expect(problem.cause).toMatch(/private key may have changed/);
    expect(problem.fix?.type).toBe('install');
  });

  it('says who can reconnect Bitbucket Server', () => {
    const problem = getIntegrationProblem(
      'unauthorized',
      integration,
      GitHubIntegrationProviderFixture({
        key: 'bitbucket_server',
        name: 'Bitbucket Server',
      })
    );

    expect(problem.solution).toMatch(/^Whoever connected it can sign in again\./);
    expect(problem.showUninstallWarning).toBe(true);
  });

  it('does not claim to know whether Cursor Origin suspended or removed the app', () => {
    const problem = getIntegrationProblem(
      'installation_suspended',
      integration,
      GitHubIntegrationProviderFixture({key: 'cursor_origin', name: 'Cursor Origin'})
    );

    expect(problem.title).toBe(
      'The Sentry app was suspended or removed on Cursor Origin'
    );
    expect(problem.fix?.type).toBe('install');
  });

  it.each(['configuration_error', 'host_unreachable'])(
    'links to the settings that hold the Perforce address for %s',
    reason => {
      expect(getIntegrationProblem(reason, integration, perforce).fix).toEqual({
        type: 'configure',
        label: 'Open settings',
      });
    }
  );

  it('explains a reason it does not know', () => {
    expect(getIntegrationProblem('something_new', integration, github).title).toBe(
      "Sentry can't access acme-labs"
    );
  });
});
