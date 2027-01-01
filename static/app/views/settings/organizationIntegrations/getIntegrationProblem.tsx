import {t} from 'sentry/locale';
import type {
  IntegrationProvider,
  OrganizationIntegration,
} from 'sentry/types/integrations';
import {getProviderConfigUrl} from 'sentry/views/settings/organizationRepositories/getProviderConfigUrl';

type IntegrationFix =
  /** Go to the provider's site. */
  | {label: string; type: 'external'; url: string}
  /** Go through the install flow again, which replaces the login Sentry uses. */
  | {label: string; type: 'install'}
  /** Change the address or login on the integration's page in Sentry. */
  | {label: string; type: 'configure'};

interface IntegrationProblem {
  /** What's wrong. */
  cause: string;
  /** How to fix it, for people who can. */
  solution: string;
  title: string;
  fix?: IntegrationFix;
  /** The customer may have to allow Sentry's IP addresses. */
  showIpAddresses?: boolean;
  /** The solution may be to uninstall this installation, which deletes its code mappings. */
  showUninstallWarning?: boolean;
}

/** Providers that Sentry logs in to as a user, so signing in again fixes a broken login. */
const LOGIN_PROVIDERS = ['gitlab', 'vsts', 'bitbucket_server'];

function getHost(integration: OrganizationIntegration) {
  return integration.domainName?.replace(/^https?:\/\//, '').split('/')[0];
}

/** Where a GitHub organization's owner edits its IP allow list. */
function getIpAllowListUrl(integration: OrganizationIntegration) {
  const [host, account] = integration.domainName?.split('/') ?? [];
  if (integration.accountType !== 'Organization' || !host || !account) {
    return getProviderConfigUrl(integration);
  }
  return `https://${host}/organizations/${account}/settings/security`;
}

function getLink(label: string, url: string | null): IntegrationFix | undefined {
  return url ? {type: 'external', label, url} : undefined;
}

/**
 * GitLab integrations from before their id included the organization can't go through the
 * install flow again until they're uninstalled.
 */
function isLegacyGitLab({externalId, organizationId, provider}: OrganizationIntegration) {
  return provider.key === 'gitlab' && !externalId.endsWith(`-${organizationId}`);
}

function getLoginFix(provider: IntegrationProvider): IntegrationFix | undefined {
  if (provider.key === 'perforce') {
    return {type: 'configure', label: t('Update login')};
  }
  if (LOGIN_PROVIDERS.includes(provider.key) && provider.canAdd) {
    return {type: 'install', label: t('Reconnect %s', provider.name)};
  }
  return undefined;
}

function getLoginSolution(provider: IntegrationProvider) {
  switch (provider.key) {
    case 'perforce':
      return t('Update it to reconnect.');
    case 'bitbucket_server':
      // Its login belongs to the consumer key, which only one Sentry user can hold.
      return t(
        'Whoever connected it can sign in again. Anyone else has to add it with a new consumer key, then uninstall this one.'
      );
    case 'gitlab':
      // The install form starts empty. Another group adds a new installation, and leaving out
      // subgroups stops the sync from finding their repositories.
      return t(
        'Sign in again to reconnect. Enter the same group as before, and turn on Include Subgroups if it was on, or Sentry may disable some repositories.'
      );
    default:
      return t('Sign in again to reconnect.');
  }
}

/**
 * Explains why Sentry can't access an integration and how to fix it. The reasons are the
 * backend's `CUSTOMER_FIXABLE_HALT_REASONS`.
 */
export function getIntegrationProblem(
  reason: string,
  integration: OrganizationIntegration,
  provider: IntegrationProvider
): IntegrationProblem {
  const {name} = integration;
  const host = getHost(integration) ?? provider.name;
  const loginFix = getLoginFix(provider);
  const isPerforce = provider.key === 'perforce';
  const needsUninstall = isLegacyGitLab(integration);

  switch (reason) {
    case 'ip_allow_list':
      return {
        title: t("%s is blocking Sentry's IP addresses", provider.name),
        cause: t(
          "%s only allows approved IP addresses, and Sentry's aren't on its list.",
          name
        ),
        solution: t('A %s organization owner can add them.', provider.name),
        fix: getLink(
          t('Open %s settings', provider.name),
          getIpAllowListUrl(integration)
        ),
        showIpAddresses: true,
      };

    case 'installation_suspended':
      // Cursor Origin doesn't say which of the two happened.
      if (provider.key === 'cursor_origin') {
        return {
          title: t('The Sentry app was suspended or removed on %s', provider.name),
          cause: t('Sentry no longer has access to %s.', name),
          solution: t(
            'Unsuspend it there, or install it again. If that adds a new installation, uninstall this one.'
          ),
          fix: provider.canAdd
            ? {type: 'install', label: t('Reinstall on %s', provider.name)}
            : undefined,
          showUninstallWarning: true,
        };
      }
      return {
        title: t('The Sentry app is suspended on %s', provider.name),
        cause: t("Someone suspended Sentry's access to %s.", name),
        solution: t('A %s organization owner can unsuspend it.', provider.name),
        fix: getLink(
          t('Unsuspend on %s', provider.name),
          getProviderConfigUrl(integration)
        ),
      };

    case 'installation_not_found':
      return {
        title: t('The Sentry app was removed from %s', provider.name),
        cause: t("It's no longer installed for %s.", name),
        solution: t(
          'Install it again to reconnect. If that adds a new installation, uninstall this one.'
        ),
        fix: provider.canAdd
          ? {type: 'install', label: t('Reinstall on %s', provider.name)}
          : undefined,
        showUninstallWarning: true,
      };

    case 'host_timeout':
    case 'host_unreachable':
      return {
        title: t("Sentry can't reach %s", host),
        cause: t("The server isn't responding."),
        solution: isPerforce
          ? t(
              "Check that its address is right, that it's online, and that it accepts connections from Sentry."
            )
          : t("Check that it's online and accepts connections from Sentry."),
        fix: isPerforce ? {type: 'configure', label: t('Open settings')} : undefined,
        showIpAddresses: true,
      };

    case 'too_many_redirects':
    case 'unsupported_response':
      return {
        title: t("Sentry can't use %s's API", host),
        cause: t("The server's response wasn't what Sentry expected."),
        solution: t(
          "Check that a login page, proxy, or firewall isn't in the way of requests from Sentry."
        ),
        showIpAddresses: true,
      };

    case 'authorization_failed':
    case 'identity_not_found':
    case 'identity_not_valid':
    case 'unauthorized':
      if (loginFix) {
        return {
          title: t("Sentry's %s login no longer works", provider.name),
          cause: t('It may have expired, been revoked, or lost access.'),
          solution: needsUninstall
            ? t('Uninstall this installation, then install it again.')
            : getLoginSolution(provider),
          showUninstallWarning: needsUninstall || provider.key === 'bitbucket_server',
          fix: needsUninstall ? undefined : loginFix,
        };
      }
      // Sentry logs in with the app's private key, which only the install flow can replace.
      if (provider.key === 'github_enterprise') {
        return {
          title: t("%s refused Sentry's request", provider.name),
          cause: t(
            "The Sentry app's private key may have changed, or the app lost access to %s.",
            name
          ),
          solution: t(
            "Check the app's access there. If its key changed, set it up again with the new one."
          ),
          fix: provider.canAdd
            ? {type: 'install', label: t('Set up %s again', provider.name)}
            : undefined,
        };
      }
      return {
        title: t("%s refused Sentry's request", provider.name),
        cause: t("%s didn't tell us why.", provider.name),
        solution: t('Check that the Sentry app still has access to %s.', name),
        fix: getLink(
          t('Open %s settings', provider.name),
          getProviderConfigUrl(integration)
        ),
      };

    case 'configuration_error':
    case 'not_found': {
      const problem = {
        title: t("Sentry's connection to %s isn't set up correctly", provider.name),
        cause: t("Sentry can't access %s with its current settings.", name),
      };
      if (isPerforce) {
        return {
          ...problem,
          solution: t(
            'Check the server address, login, SSL fingerprint, and server encoding.'
          ),
          fix: {type: 'configure', label: t('Open settings')},
        };
      }
      if (needsUninstall) {
        return {
          ...problem,
          solution: t('Uninstall this installation, then install it again.'),
          showUninstallWarning: true,
        };
      }
      // GitLab also reports this when the login is missing or can't see the group anymore.
      if (provider.key === 'gitlab') {
        return {
          ...problem,
          solution: t(
            'Check that it still exists and that you have access to it, then sign in again. Enter the same group as before, and turn on Include Subgroups if it was on, or Sentry may disable some repositories. If it moved, add it again with the new address and uninstall this one.'
          ),
          fix: loginFix,
          showUninstallWarning: true,
        };
      }
      // The address is part of the install flow, and changing it adds a new installation.
      return {
        ...problem,
        solution: t(
          'Check that it still exists. If it moved, add it again with the new address and uninstall this one.'
        ),
        fix: provider.canAdd
          ? {type: 'install', label: t('Set up %s again', provider.name)}
          : undefined,
        showUninstallWarning: true,
      };
    }

    // A reason that the backend added after this page loaded.
    default:
      return {
        title: t("Sentry can't access %s", name),
        cause: t("Something on %s's side is blocking it.", provider.name),
        solution: t('Check that Sentry still has access to it.'),
        fix: getLink(
          t('Open %s settings', provider.name),
          getProviderConfigUrl(integration)
        ),
      };
  }
}
