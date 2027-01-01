import {getWizardCommands, getWizardSnippet} from './wizardSnippet';

const target = {organization: {slug: 'org-slug'}, project: {slug: 'project-slug'}};

describe('getWizardSnippet', () => {
  it('passes the org and project as the target before the integration', () => {
    expect(getWizardSnippet('nextjs', target)).toBe(
      'npx sentry@latest wizard org-slug/project-slug nextjs'
    );
  });

  it('leaves out a missing project', () => {
    expect(getWizardSnippet('sourcemaps', {organization: {slug: 'org-slug'}})).toBe(
      'npx sentry@latest wizard org-slug/ sourcemaps'
    );
  });

  it('leaves out a missing org', () => {
    expect(getWizardSnippet('sourcemaps', {project: {slug: 'project-slug'}})).toBe(
      'npx sentry@latest wizard /project-slug sourcemaps'
    );
  });

  it('passes only the integration without an org or project', () => {
    expect(getWizardSnippet('sourcemaps', {})).toBe(
      'npx sentry@latest wizard sourcemaps'
    );
  });

  it('logs in to a self-hosted instance before the wizard', () => {
    expect(
      getWizardSnippet('nextjs', {
        ...target,
        isSelfHosted: true,
        urlPrefix: 'https://sentry.example.com',
      })
    ).toBe(
      [
        '# Self-hosted Sentry: log in to your instance first, see https://cli.sentry.dev/self-hosted/',
        'npx sentry@latest auth login --url https://sentry.example.com',
        'npx sentry@latest wizard org-slug/project-slug nextjs',
      ].join('\n')
    );
  });

  it('has no login on sentry.io', () => {
    expect(
      getWizardSnippet('nextjs', {
        ...target,
        isSelfHosted: false,
        urlPrefix: 'https://sentry.io',
      })
    ).toBe('npx sentry@latest wizard org-slug/project-slug nextjs');
  });
});

describe('getWizardCommands', () => {
  it('calls the CLI by the given command in each line', () => {
    expect(
      getWizardCommands('sentry', 'ios', {
        ...target,
        isSelfHosted: true,
        urlPrefix: 'https://sentry.example.com',
      })
    ).toBe(
      [
        '# Self-hosted Sentry: log in to your instance first, see https://cli.sentry.dev/self-hosted/',
        'sentry auth login --url https://sentry.example.com',
        'sentry wizard org-slug/project-slug ios',
      ].join('\n')
    );
  });
});
