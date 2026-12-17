import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';
import {ProjectKeysFixture} from 'sentry-fixture/projectKeys';

import {render, screen} from 'sentry-test/reactTestingLibrary';

import {
  getAgentSetupPrompt,
  ManualInstrumentationNote,
} from './llmOnboardingInstructions';

describe('getAgentSetupPrompt', () => {
  it.each(['node', undefined] as const)(
    'includes project context and documentation links for platform %s',
    platform => {
      const organization = OrganizationFixture();
      const project = ProjectFixture({platform});
      const dsn = ProjectKeysFixture()[0].dsn.public;

      const prompt = getAgentSetupPrompt({
        organizationSlug: organization.slug,
        project,
        dsn,
      });

      expect(prompt).toContain(`${organization.slug}/${project.slug}`);
      expect(prompt).toContain(dsn);
      expect(prompt).toContain(`Platform hint: ${platform ?? 'unknown'}`);
      expect(prompt).toContain('https://skills.sentry.dev/agent-tracing');
      expect(prompt).toContain('https://docs.sentry.io/ai/agent-plugin/');
    }
  );

  it.each([
    'node',
    'javascript-nextjs',
    'node-cloudflare-workers',
    'node-cloudflare-pages',
    'bun',
    'deno',
    'python',
    'python-fastapi',
    'php-laravel',
    'other',
    undefined,
  ] as const)(
    'delegates data collection guidance to the agent tracing skill on %s',
    platform => {
      const prompt = getAgentSetupPrompt({
        organizationSlug: OrganizationFixture().slug,
        project: ProjectFixture({platform}),
        dsn: ProjectKeysFixture()[0]!.dsn.public,
      });

      expect(prompt).toContain('https://skills.sentry.dev/agent-tracing');
      expect(prompt).not.toContain('which AI inputs and outputs the SDK sends');
      expect(prompt).not.toContain('#dataCollection');
    }
  );
});

describe('ManualInstrumentationNote', () => {
  const docsLink = <a href="https://docs.sentry.io">docs</a>;

  it('does not name a copy button that only some setup pages show', () => {
    const organization = OrganizationFixture();

    render(<ManualInstrumentationNote docsLink={docsLink} />, {organization});

    expect(screen.getByText(/let an AI coding agent do it for you/)).toBeInTheDocument();
    expect(screen.queryByText(/Copy instructions/)).not.toBeInTheDocument();
  });
});
