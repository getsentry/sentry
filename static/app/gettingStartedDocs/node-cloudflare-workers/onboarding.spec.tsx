import {renderWithOnboardingLayout} from 'sentry-test/onboarding/renderWithOnboardingLayout';
import {screen} from 'sentry-test/reactTestingLibrary';
import {textWithMarkupMatcher} from 'sentry-test/utils';

import {ProductSolution} from 'sentry/components/onboarding/gettingStartedDoc/types';

import {CloudflareSetupType} from './utils';
import {docs} from '.';

describe('cloudflare onboarding docs', () => {
  it('renders onboarding docs correctly', () => {
    renderWithOnboardingLayout(docs);

    // Renders main headings
    expect(screen.getByRole('heading', {name: 'Install'})).toBeInTheDocument();
    expect(screen.getByRole('heading', {name: 'Configure SDK'})).toBeInTheDocument();
    expect(
      screen.getByRole('heading', {name: /Upload Source Maps/i})
    ).toBeInTheDocument();
    expect(screen.getByRole('heading', {name: 'Verify'})).toBeInTheDocument();
  });

  it('sets up the Vite plugin by default', () => {
    renderWithOnboardingLayout(docs);

    expect(
      screen.getByText(
        textWithMarkupMatcher(
          /import \{ sentryCloudflareVitePlugin \} from "@sentry\/cloudflare\/vite"/
        )
      )
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        textWithMarkupMatcher(/export default defineCloudflareOptions\(\(env\) => \(\{/)
      )
    ).toBeInTheDocument();
    expect(
      screen.queryByText(textWithMarkupMatcher(/Sentry\.withSentry\(/))
    ).not.toBeInTheDocument();
  });

  it.each([
    CloudflareSetupType.VITE,
    CloudflareSetupType.VITE_WRANGLER,
    CloudflareSetupType.MANUAL,
    CloudflareSetupType.PAGES,
  ])('sets no nodejs_compat flag in the config snippets for the %s setup', setupType => {
    renderWithOnboardingLayout(docs, {selectedOptions: {setupType}});

    expect(
      screen.queryByText(textWithMarkupMatcher(/compatibilityFlags|compatibility_flags/))
    ).not.toBeInTheDocument();
    expect(screen.getByRole('link', {name: 'Node.js compatibility'})).toHaveAttribute(
      'href',
      'https://developers.cloudflare.com/workers/runtime-apis/nodejs/'
    );
  });

  it('shows only cloudflare.config.ts and the cf commands for the default setup', () => {
    renderWithOnboardingLayout(docs);

    expect(
      screen.getByText(textWithMarkupMatcher(/compatibilityDate: "/))
    ).toBeInTheDocument();
    expect(
      screen.getByText(textWithMarkupMatcher(/cf deploy {2}# build and deploy/))
    ).toBeInTheDocument();
    expect(
      screen.queryByText(textWithMarkupMatcher(/"compatibility_date": "/))
    ).not.toBeInTheDocument();
    expect(
      screen.queryByText(
        textWithMarkupMatcher(/wrangler\.(jsonc|toml)|wrangler (dev|deploy)|cf migrate/)
      )
    ).not.toBeInTheDocument();
  });

  it('builds with Vite and deploys with Wrangler for the Vite and Wrangler setup', () => {
    renderWithOnboardingLayout(docs, {
      selectedOptions: {setupType: CloudflareSetupType.VITE_WRANGLER},
    });

    expect(
      screen.getByText(textWithMarkupMatcher(/"compatibility_date": "/))
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        textWithMarkupMatcher(/after version 1 of the Cloudflare Vite plugin/)
      )
    ).toBeInTheDocument();
    expect(
      screen.getByText(textWithMarkupMatcher(/vite build && wrangler deploy/))
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        textWithMarkupMatcher(
          /import \{ sentryCloudflareVitePlugin \} from "@sentry\/cloudflare\/vite"/
        )
      )
    ).toBeInTheDocument();
    expect(
      screen.queryByText(textWithMarkupMatcher(/compatibilityDate: "/))
    ).not.toBeInTheDocument();
    expect(
      screen.queryByText(textWithMarkupMatcher(/cf deploy {2}# build and deploy/))
    ).not.toBeInTheDocument();
  });

  it.each([CloudflareSetupType.MANUAL, CloudflareSetupType.PAGES])(
    'only shows the wrangler config for the %s setup',
    setupType => {
      renderWithOnboardingLayout(docs, {selectedOptions: {setupType}});

      expect(
        screen.getByText(textWithMarkupMatcher(/"compatibility_date": "/))
      ).toBeInTheDocument();
      expect(
        screen.queryByText(textWithMarkupMatcher(/compatibilityDate: "/))
      ).not.toBeInTheDocument();
    }
  );

  it('wraps the handler manually when the manual setup type is selected', () => {
    renderWithOnboardingLayout(docs, {
      selectedOptions: {setupType: CloudflareSetupType.MANUAL},
    });

    expect(
      screen.getByText(
        textWithMarkupMatcher(
          /import \* as Sentry from "@sentry\/cloudflare";\s+export default Sentry\.withSentry\(\s+\(env: Env\) => \(\{\s+dsn:/
        )
      )
    ).toBeInTheDocument();
    expect(
      screen.queryByText(textWithMarkupMatcher(/sentryCloudflareVitePlugin/))
    ).not.toBeInTheDocument();
  });

  it('sets up Pages middleware when the pages setup type is selected', () => {
    renderWithOnboardingLayout(docs, {
      selectedOptions: {setupType: CloudflareSetupType.PAGES},
    });

    expect(
      screen.getByText(textWithMarkupMatcher(/Sentry\.sentryPagesPlugin\(/))
    ).toBeInTheDocument();
    expect(
      screen.queryByText(textWithMarkupMatcher(/sentryCloudflareVitePlugin/))
    ).not.toBeInTheDocument();
    expect(
      screen.queryByText(textWithMarkupMatcher(/Sentry\.withSentry\(/))
    ).not.toBeInTheDocument();
    expect(screen.getByRole('link', {name: 'migrate to Workers'})).toBeInTheDocument();
  });

  it('throws the verify error inside the fetch handler for the Vite setup', () => {
    renderWithOnboardingLayout(docs);

    expect(
      screen.getByText(
        textWithMarkupMatcher(
          /async fetch\(request\) \{\s+const url = new URL\(request\.url\);\s+if \(url\.pathname === "\/debug-sentry"\) \{\s+throw new Error\("Sentry Test Error"\);/
        )
      )
    ).toBeInTheDocument();
    expect(
      screen.queryByText(textWithMarkupMatcher(/setTimeout/))
    ).not.toBeInTheDocument();
  });

  it('throws the verify error inside the wrapped fetch handler for the manual setup', () => {
    renderWithOnboardingLayout(docs, {
      selectedOptions: {setupType: CloudflareSetupType.MANUAL},
    });

    expect(
      screen.getByText(
        textWithMarkupMatcher(
          /async fetch\(request, env, ctx\) \{\s+const url = new URL\(request\.url\);\s+if \(url\.pathname === "\/debug-sentry"\) \{\s+throw new Error\("Sentry Test Error"\);/
        )
      )
    ).toBeInTheDocument();
  });

  it('imports Sentry in the verify snippet when logs are selected', () => {
    renderWithOnboardingLayout(docs, {
      selectedProducts: [ProductSolution.ERROR_MONITORING, ProductSolution.LOGS],
    });

    expect(
      screen.getByText(
        textWithMarkupMatcher(
          /import \* as Sentry from "@sentry\/cloudflare";\s+export default \{\s+async fetch\(request\)/
        )
      )
    ).toBeInTheDocument();
  });

  it('throws the verify error directly in the Pages function', () => {
    renderWithOnboardingLayout(docs, {
      selectedOptions: {setupType: CloudflareSetupType.PAGES},
    });

    expect(
      screen.getByText(
        textWithMarkupMatcher(
          /export function onRequest\(context\) \{\s+throw new Error\("Sentry Test Error"\);/
        )
      )
    ).toBeInTheDocument();
    expect(
      screen.queryByText(textWithMarkupMatcher(/setTimeout/))
    ).not.toBeInTheDocument();
  });

  it('tells Pages users where to put and how to trigger the verify snippet', () => {
    renderWithOnboardingLayout(docs, {
      selectedOptions: {setupType: CloudflareSetupType.PAGES},
    });

    expect(
      screen.getByText(
        textWithMarkupMatcher(
          /Add it to a functions\/customerror\.js file, then access the \/customerror path/
        )
      )
    ).toBeInTheDocument();
  });

  it('displays sample rates by default', () => {
    renderWithOnboardingLayout(docs, {
      selectedProducts: [
        ProductSolution.ERROR_MONITORING,
        ProductSolution.PERFORMANCE_MONITORING,
      ],
    });

    expect(
      screen.getByText(textWithMarkupMatcher(/tracesSampleRate/))
    ).toBeInTheDocument();
  });

  it('displays logs integration next step when logs are selected', () => {
    renderWithOnboardingLayout(docs, {
      selectedProducts: [ProductSolution.ERROR_MONITORING, ProductSolution.LOGS],
    });

    expect(screen.getByText('Logging Integrations')).toBeInTheDocument();
  });

  it('does not display logs integration next step when logs are not selected', () => {
    renderWithOnboardingLayout(docs, {
      selectedProducts: [ProductSolution.ERROR_MONITORING],
    });

    expect(screen.queryByText('Logging Integrations')).not.toBeInTheDocument();
  });

  it('displays logging code in verify section when logs are selected', () => {
    renderWithOnboardingLayout(docs, {
      selectedProducts: [ProductSolution.ERROR_MONITORING, ProductSolution.LOGS],
    });

    expect(
      screen.getByText(
        textWithMarkupMatcher(/Sentry\.logger\.info\('User triggered test error'/)
      )
    ).toBeInTheDocument();
  });

  it('does not display logging code in verify section when logs are not selected', () => {
    renderWithOnboardingLayout(docs, {
      selectedProducts: [ProductSolution.ERROR_MONITORING],
    });

    expect(
      screen.queryByText(
        textWithMarkupMatcher(/Sentry\.logger\.info\('User triggered test error'/)
      )
    ).not.toBeInTheDocument();
  });

  it('displays cloudflare features next step', () => {
    renderWithOnboardingLayout(docs);

    expect(screen.getByText('Cloudflare Features')).toBeInTheDocument();
  });

  it('displays metrics code in verify section when metrics are selected', () => {
    renderWithOnboardingLayout(docs, {
      selectedProducts: [ProductSolution.ERROR_MONITORING, ProductSolution.METRICS],
    });

    expect(
      screen.getByText(
        textWithMarkupMatcher(/Sentry\.metrics\.count\('test_counter', 1\)/)
      )
    ).toBeInTheDocument();
  });

  it('does not display metrics code in verify section when metrics are not selected', () => {
    renderWithOnboardingLayout(docs, {
      selectedProducts: [ProductSolution.ERROR_MONITORING],
    });

    expect(
      screen.queryByText(
        textWithMarkupMatcher(/Sentry\.metrics\.count\('test_counter', 1\)/)
      )
    ).not.toBeInTheDocument();
  });
});
