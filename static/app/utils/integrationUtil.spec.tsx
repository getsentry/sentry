import {GitHubIntegrationFixture} from 'sentry-fixture/githubIntegration';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {SentryAppFixture} from 'sentry-fixture/sentryApp';

import {
  getAlertText,
  getIntegrationNoun,
  getIntegrationSourceUrl,
  isSentryAppHiddenForOrg,
} from './integrationUtil';

describe('getIntegrationSourceUrl()', () => {
  it('returns the correct url for Bitbucket', () => {
    const result = getIntegrationSourceUrl('bitbucket', 'https://example.com', 10);
    expect(result).toBe('https://example.com#lines-10');
  });

  it('returns the correct url for Bitbucket Server', () => {
    const result = getIntegrationSourceUrl('bitbucket_server', 'https://example.com', 10);
    expect(result).toBe('https://example.com#lines-10');
  });

  it('returns the correct url for GitHub', () => {
    const result = getIntegrationSourceUrl('github', 'https://example.com', 10);
    expect(result).toBe('https://example.com#L10');
  });

  it('returns the correct url for GitHub Enterprise', () => {
    const result = getIntegrationSourceUrl(
      'github_enterprise',
      'https://example.com',
      10
    );
    expect(result).toBe('https://example.com#L10');
  });

  it('returns the correct url for VSTS', () => {
    const result = getIntegrationSourceUrl('vsts', 'https://example.com', 10);
    expect(result).toBe(
      'https://example.com/?line=10&lineEnd=11&lineStartColumn=1&lineEndColumn=1&lineStyle=plain&_a=contents'
    );
  });
});

describe('getIntegrationNoun()', () => {
  it('returns "GitHub App installation" for github', () => {
    expect(getIntegrationNoun('github')).toBe('GitHub App installation');
  });

  it('returns "workspace" for slack', () => {
    expect(getIntegrationNoun('slack')).toBe('workspace');
  });

  it('returns "installation" for unknown providers', () => {
    expect(getIntegrationNoun('jira')).toBe('installation');
  });
});

describe('getAlertText()', () => {
  it('returns undefined when no integrations are provided', () => {
    expect(getAlertText()).toBeUndefined();
    expect(getAlertText([])).toBeUndefined();
  });

  it('returns undefined when no integration is out of date', () => {
    const integration = GitHubIntegrationFixture({outOfDate: false});
    expect(getAlertText([integration])).toBeUndefined();
  });

  it('returns the GitHub message for an outdated github integration', () => {
    const integration = GitHubIntegrationFixture({outOfDate: true});
    expect(getAlertText([integration])).toBe(
      'Update to the latest version of our GitHub App to get access to the latest features.'
    );
  });

  it('returns the Slack message for an outdated slack integration', () => {
    const integration = GitHubIntegrationFixture({
      outOfDate: true,
      provider: {...GitHubIntegrationFixture().provider, key: 'slack', name: 'Slack'},
    });
    expect(getAlertText([integration])).toBe(
      'Chat, ask questions, and debug with Sentry in the new Slack app. Please reinstall the Slack app on your workspace to get started.'
    );
  });

  it('returns undefined for an outdated integration of another provider', () => {
    const integration = GitHubIntegrationFixture({
      outOfDate: true,
      provider: {...GitHubIntegrationFixture().provider, key: 'jira', name: 'Jira'},
    });
    expect(getAlertText([integration])).toBeUndefined();
  });
});

describe('isSentryAppHiddenForOrg()', () => {
  const organization = OrganizationFixture({slug: 'customer'});
  const salesOnlyApp = SentryAppFixture({
    status: 'published',
    owner: {id: 2, slug: 'another-org'},
    metadata: {sales_only: true},
  });

  it('hides sales-only apps from organizations without the feature', () => {
    expect(isSentryAppHiddenForOrg(salesOnlyApp, organization, false)).toBe(true);
  });

  it('shows sales-only apps to organizations with the feature', () => {
    const enterpriseOrg = OrganizationFixture({features: ['integrations-sales-only']});
    expect(isSentryAppHiddenForOrg(salesOnlyApp, enterpriseOrg, false)).toBe(false);
  });

  it('shows sales-only apps that are already installed', () => {
    expect(isSentryAppHiddenForOrg(salesOnlyApp, organization, true)).toBe(false);
  });

  it('shows sales-only apps to the organization that owns them', () => {
    const ownerOrg = OrganizationFixture({slug: 'another-org'});
    expect(isSentryAppHiddenForOrg(salesOnlyApp, ownerOrg, false)).toBe(false);
  });

  it('shows apps that are not sales-only', () => {
    const app = SentryAppFixture({status: 'published'});
    expect(isSentryAppHiddenForOrg(app, organization, false)).toBe(false);
  });
});
