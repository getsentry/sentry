import {getWizardArgs, getWizardSnippet} from './wizardSnippet';

describe('getWizardSnippet', () => {
  it('passes the org and project as the target before the integration', () => {
    expect(
      getWizardSnippet('nextjs', {
        organization: {slug: 'org-slug'},
        project: {slug: 'project-slug'},
      })
    ).toBe('npx sentry@latest wizard org-slug/project-slug nextjs');
  });
});

describe('getWizardArgs', () => {
  it('leaves out a missing project', () => {
    expect(getWizardArgs('sourcemaps', {organization: {slug: 'org-slug'}})).toBe(
      'org-slug/ sourcemaps'
    );
  });

  it('leaves out a missing org', () => {
    expect(getWizardArgs('sourcemaps', {project: {slug: 'project-slug'}})).toBe(
      '/project-slug sourcemaps'
    );
  });

  it('passes only the integration without an org or project', () => {
    expect(getWizardArgs('sourcemaps', {})).toBe('sourcemaps');
  });
});
