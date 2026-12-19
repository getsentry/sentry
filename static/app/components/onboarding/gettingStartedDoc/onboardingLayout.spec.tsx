import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';

import {render, screen} from 'sentry-test/reactTestingLibrary';

import {OnboardingLayout, type OnboardingLayoutProps} from './onboardingLayout';
import type {Docs, OnboardingConfig} from './types';
import {ProductSolution, StepType} from './types';

function makeDocsConfig(overrides: Partial<OnboardingConfig> = {}): Docs {
  const base: OnboardingConfig = {
    install: () => [
      {type: StepType.INSTALL, content: [{type: 'text', text: 'Install the SDK'}]},
    ],
    configure: () => [],
    verify: () => [],
    ...overrides,
  };
  return {onboarding: base};
}

function renderLayout(
  docsConfig: Docs,
  features: string[] = [],
  props: Partial<OnboardingLayoutProps> = {}
) {
  const organization = OrganizationFixture({features});
  const project = ProjectFixture({organization});

  MockApiClient.addMockResponse({
    url: `/organizations/${organization.slug}/sdks/`,
    body: {},
  });

  MockApiClient.addMockResponse({
    url: `/projects/${organization.slug}/${project.slug}/keys/test-key/`,
    method: 'PUT',
    body: [],
  });

  return render(
    <OnboardingLayout
      docsConfig={docsConfig}
      project={project}
      dsn={{
        public: 'test-dsn',
        secret: 'test-secret',
        cdn: 'test-cdn',
        crons: 'test-crons',
        security: 'test-security',
        csp: 'test-csp',
        minidump: 'test-minidump',
        unreal: 'test-unreal',
        playstation: 'test-playstation',
        integration: 'test-integration',
        otlp_traces: 'test-otlp_traces',
        otlp_logs: 'test-otlp_logs',
      }}
      platformKey="javascript"
      projectKeyId="test-key"
      {...props}
    />,
    {
      organization,
      initialRouterConfig: {
        location: {
          pathname: `/organizations/${organization.slug}/projects/${project.slug}/getting-started/`,
        },
        route: '/organizations/:orgId/projects/:projectId/getting-started/',
      },
    }
  );
}

describe('OnboardingLayout', () => {
  it('shows the DSN in the configure snippet without a separate copy DSN button', () => {
    renderLayout(
      makeDocsConfig({
        configure: params => [
          {
            type: StepType.CONFIGURE,
            content: [
              {
                type: 'code',
                language: 'javascript',
                code: `Sentry.init({dsn: "${params.dsn.public}"});`,
              },
            ],
          },
        ],
      })
    );

    expect(screen.getByRole('heading', {name: 'Configure SDK'})).toBeInTheDocument();
    expect(screen.getByText(/test-dsn/)).toBeInTheDocument();
    expect(screen.queryByRole('button', {name: 'Copy DSN'})).not.toBeInTheDocument();
  });

  describe('hideInstructionsCopy', () => {
    it('shows copy instructions button', () => {
      renderLayout(makeDocsConfig());
      expect(screen.getByRole('button', {name: 'Copy instructions'})).toBeInTheDocument();
    });

    it('hides copy instructions button when hideInstructionsCopy is set', () => {
      renderLayout(makeDocsConfig({hideInstructionsCopy: true}));
      expect(
        screen.queryByRole('button', {name: 'Copy instructions'})
      ).not.toBeInTheDocument();
    });
  });

  describe('with the product picker hidden', () => {
    it('reports the picked products, as the picker does on mount', () => {
      const onLoad = jest.fn();
      renderLayout(makeDocsConfig({onProductSelectionLoad: () => onLoad}), [], {
        hideProductSelection: true,
        activeProductSelection: [ProductSolution.SESSION_REPLAY],
      });

      expect(onLoad).toHaveBeenCalledTimes(1);
      expect(onLoad).toHaveBeenCalledWith([ProductSolution.SESSION_REPLAY]);
    });

    it('does not report them again for the verify part', () => {
      const onLoad = jest.fn();
      renderLayout(makeDocsConfig({onProductSelectionLoad: () => onLoad}), [], {
        hideProductSelection: true,
        activeProductSelection: [ProductSolution.SESSION_REPLAY],
        docsPart: 'verify',
      });

      expect(onLoad).not.toHaveBeenCalled();
    });
  });
});
