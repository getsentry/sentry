import {ExternalLink} from '@sentry/scraps/link';

import type {ContentBlock} from 'sentry/components/onboarding/gettingStartedDoc/contentBlocks/types';
import type {OnboardingConfig} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {StepType} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {
  getDataCollectionStep,
  getUploadSourceMapsStep,
} from 'sentry/components/onboarding/gettingStartedDoc/utils';
import {getInstallCodeBlock} from 'sentry/gettingStartedDocs/node/utils';
import {t, tct} from 'sentry/locale';

import type {Params, PlatformOptions} from './utils';
import {getCompatibilityDate, isCfSetup, isPagesSetup, isViteSetup} from './utils';

const getSdkConfigureSnippetCloudflareConfig = () => `
import { defineConfig } from "cf/config";
import * as entrypoint from "./src/index.ts" with { type: "cf-worker" };

export default defineConfig({
  worker: {
    name: "my-worker",
    entrypoint,
    compatibilityDate: "${getCompatibilityDate()}",
  },
});`;

const getSdkConfigureSnippetToml = () => `
compatibility_date = "${getCompatibilityDate()}"
`;

const getSdkConfigureSnippetJson = () => `
{
  "compatibility_date": "${getCompatibilityDate()}"
}`;

const getSdkOptionsSnippet = (params: Params, indent: string) =>
  `${indent}dsn: "${params.dsn.public}",${
    params.isPerformanceSelected
      ? `
${indent}// Set tracesSampleRate to 1.0 to capture 100% of spans for tracing.
${indent}// Learn more at
${indent}// https://docs.sentry.io/platforms/javascript/configuration/options/#traces-sample-rate
${indent}tracesSampleRate: 1.0,`
      : ''
  }`;

const getViteConfigSnippet = () => `
import { cloudflare } from "@cloudflare/vite-plugin";
import { sentryCloudflareVitePlugin } from "@sentry/cloudflare/vite";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [cloudflare(), sentryCloudflareVitePlugin()],
});`;

const getCfCommandsSnippet = () => `
cf dev     # local development
cf deploy  # build and deploy`;

const getViteWranglerCommandsSnippet = () => `
vite dev                       # local development
vite build && wrangler deploy  # build and deploy`;

const getInstrumentFileSnippet = (params: Params) => `
import { defineCloudflareOptions } from "@sentry/cloudflare";

export default defineCloudflareOptions((env) => ({
${getSdkOptionsSnippet(params, '  ')}
}));`;

const getSdkSetupSnippet = (
  options: string,
  fetchBody = `      return new Response('Hello World!');`
) => `
import * as Sentry from "@sentry/cloudflare";

export default Sentry.withSentry(
  (env: Env) => ({
${options}
  }),
  {
    async fetch(request, env, ctx) {
${fetchBody}
    },
  } satisfies ExportedHandler<Env>,
);`;

const getPagesSetupSnippet = (params: Params) => `
import * as Sentry from "@sentry/cloudflare";

export const onRequest = [
  // Make sure Sentry is the first middleware
  Sentry.sentryPagesPlugin((context) => ({
${getSdkOptionsSnippet(params, '    ')}
  })),
  // Add more middlewares here
];`;

const getDebugRouteSnippet = (params: Params, indent: string) =>
  `const url = new URL(request.url);

if (url.pathname === "/debug-sentry") {${
    params.isLogsSelected
      ? `
  // Send a log before throwing the error
  Sentry.logger.info('User triggered test error', {
    action: 'test_error_worker',
  });`
      : ''
  }${
    params.isMetricsSelected
      ? `
  // Send a test metric before throwing the error
  Sentry.metrics.count('test_counter', 1);`
      : ''
  }
  throw new Error("Sentry Test Error");
}

return new Response("...");`
    .split('\n')
    .map(line => (line ? `${indent}${line}` : line))
    .join('\n');

const getSentryImportForVerify = (params: Params) =>
  params.isLogsSelected || params.isMetricsSelected
    ? `
import * as Sentry from "@sentry/cloudflare";
`
    : '';

const getVerifySnippet = (params: Params) => {
  if (!isViteSetup(params)) {
    return getSdkSetupSnippet('    // ...', getDebugRouteSnippet(params, '      '));
  }

  return `${getSentryImportForVerify(params)}
export default {
  async fetch(request) {
${getDebugRouteSnippet(params, '    ')}
  },
};`;
};

const getPagesVerifySnippet = (params: Params) => `${getSentryImportForVerify(params)}
export function onRequest(context) {${
  params.isLogsSelected
    ? `
  // Send a log before throwing the error
  Sentry.logger.info('User triggered test error', {
    action: 'test_error_function',
  });`
    : ''
}${
  params.isMetricsSelected
    ? `
  // Send a test metric before throwing the error
  Sentry.metrics.count('test_counter', 1);`
    : ''
}
  throw new Error("Sentry Test Error");
}`;

const getWranglerConfigTabs = () => [
  {
    label: 'wrangler.jsonc',
    language: 'json',
    filename: 'wrangler.jsonc',
    code: getSdkConfigureSnippetJson(),
  },
  {
    label: 'wrangler.toml',
    language: 'toml',
    filename: 'wrangler.toml',
    code: getSdkConfigureSnippetToml(),
  },
];

const getNodeCompatLink = () => (
  <ExternalLink href="https://developers.cloudflare.com/workers/runtime-apis/nodejs/" />
);

const getCompatibilityContent = (params: Params): ContentBlock[] => {
  if (isCfSetup(params)) {
    return [
      {
        type: 'text',
        text: tct(
          "Set the compatibility date in your [code:cloudflare.config.ts] to today's date. With a compatibility date of [code:2026-08-04] or later, Cloudflare turns on [nodeLink:Node.js compatibility] ([code:nodejs_compat]) by default, which the SDK needs. If your project uses an older date, also add the [code:nodejs_compat] compatibility flag.",
          {code: <code />, nodeLink: getNodeCompatLink()}
        ),
      },
      {
        type: 'code',
        language: 'typescript',
        filename: 'cloudflare.config.ts',
        code: getSdkConfigureSnippetCloudflareConfig(),
      },
    ];
  }

  return [
    {
      type: 'text',
      text: tct(
        "Set the [code:compatibility_date] in your [code:wrangler.jsonc]/[code:wrangler.toml] to today's date. With a compatibility date of [code:2026-08-04] or later, Cloudflare turns on [nodeLink:Node.js compatibility] ([code:nodejs_compat]) by default, which the SDK needs. If your project uses an older date, also add the [code:nodejs_compat] compatibility flag.",
        {code: <code />, nodeLink: getNodeCompatLink()}
      ),
    },
    {type: 'code', tabs: getWranglerConfigTabs()},
  ];
};

const getSetupContent = (params: Params) => {
  if (isPagesSetup(params)) {
    return [
      {
        type: 'alert',
        alertType: 'info',
        text: tct(
          'Cloudflare recommends Workers with static assets over Pages for new projects. If you can, [migrationLink:migrate to Workers] and use one of the Workers setups above.',
          {
            migrationLink: (
              <ExternalLink href="https://developers.cloudflare.com/workers/static-assets/migration-guides/migrate-from-pages/" />
            ),
          }
        ),
      },
      {
        type: 'text',
        text: tct(
          'To use the SDK, add [code:sentryPagesPlugin] as middleware to your Pages application. We recommend a [code:functions/_middleware.js] file, so that Sentry is initialized for your entire app.',
          {code: <code />}
        ),
      },
      {
        type: 'code',
        language: 'javascript',
        filename: 'functions/_middleware.js',
        code: getPagesSetupSnippet(params),
      },
    ] as const;
  }

  if (isViteSetup(params)) {
    const pluginLink = (
      <ExternalLink href="https://developers.cloudflare.com/workers/vite-plugin/" />
    );

    return [
      {
        type: 'text',
        text: isCfSetup(params)
          ? tct(
              'Add the Sentry plugin to your [code:vite.config.ts], after the [pluginLink:Cloudflare Vite plugin]. It wraps your worker entry, and every Durable Object, Workflow and WorkerEntrypoint class in your [code:cloudflare.config.ts], at build time.',
              {code: <code />, pluginLink}
            )
          : tct(
              'Add the Sentry plugin to your [code:vite.config.ts], after version 1 of the [pluginLink:Cloudflare Vite plugin] ([code:@cloudflare/vite-plugin@1]), which reads your wrangler config. Version 2 reads only [code:cloudflare.config.ts]. The Sentry plugin wraps your worker entry, and every Durable Object, Workflow and WorkerEntrypoint class in your wrangler config, at build time.',
              {code: <code />, pluginLink}
            ),
      },
      {
        type: 'code',
        language: 'typescript',
        filename: 'vite.config.ts',
        code: getViteConfigSnippet(),
      },
      {
        type: 'text',
        text: tct(
          'Put your Sentry options in an [code:instrument.server.ts] file next to your worker entry, and default-export them through [code:defineCloudflareOptions]. The plugin picks the file up and hands the options to [code:withSentry], so your worker entry itself stays unchanged.',
          {code: <code />}
        ),
      },
      {
        type: 'code',
        language: 'typescript',
        filename: 'src/instrument.server.ts',
        code: getInstrumentFileSnippet(params),
      },
      ...(isCfSetup(params)
        ? ([
            {
              type: 'text',
              text: tct(
                'Run your worker locally with [code:cf dev] and deploy it with [code:cf deploy] from the [cliLink:Cloudflare CLI]. Both run the Vite build, so the plugin is applied.',
                {
                  code: <code />,
                  cliLink: <ExternalLink href="https://developers.cloudflare.com/cf/" />,
                }
              ),
            },
            {type: 'code', language: 'bash', code: getCfCommandsSnippet()},
          ] as const)
        : ([
            {
              type: 'text',
              text: tct(
                'Use [code:vite dev] in place of [code:wrangler dev] for local development, and run [code:vite build] before [code:wrangler deploy], so the plugin is applied. To move to the [cliLink:Cloudflare CLI] later, run [code:cf migrate].',
                {
                  code: <code />,
                  cliLink: <ExternalLink href="https://developers.cloudflare.com/cf/" />,
                }
              ),
            },
            {type: 'code', language: 'bash', code: getViteWranglerCommandsSnippet()},
          ] as const)),
    ] as const;
  }

  return [
    {
      type: 'text',
      text: tct(
        'In order to initialize the SDK, wrap your handler with the [code:withSentry] function. Note that you can turn off almost all side effects using the respective options.',
        {code: <code />}
      ),
    },
    {
      type: 'code',
      language: 'typescript',
      filename: 'src/index.ts',
      code: getSdkSetupSnippet(getSdkOptionsSnippet(params, '    ')),
    },
  ] as const;
};

export const onboarding: OnboardingConfig<PlatformOptions> = {
  introduction: () =>
    t(
      "In this quick guide you'll set up and configure the Sentry Cloudflare SDK for the use in your Cloudflare Workers or Cloudflare Pages application."
    ),
  install: params => [
    {
      type: StepType.INSTALL,
      content: [
        {type: 'text', text: t('Add the Sentry Cloudflare SDK as a dependency:')},
        getInstallCodeBlock(params, {packageName: '@sentry/cloudflare'}),
      ],
    },
  ],
  configure: params => [
    {
      type: StepType.CONFIGURE,
      content: [
        {
          type: 'text',
          text: t(
            "Configuration should happen as early as possible in your application's lifecycle."
          ),
        },
        ...getCompatibilityContent(params),
        ...getSetupContent(params),
      ],
    },
    getUploadSourceMapsStep({
      guideLink:
        'https://docs.sentry.io/platforms/javascript/guides/cloudflare/sourcemaps/',
      ...params,
    }),
    getDataCollectionStep({
      docsLink:
        'https://docs.sentry.io/platforms/javascript/guides/cloudflare/configuration/options/#dataCollection',
    }),
  ],
  verify: params => [
    {
      type: StepType.VERIFY,
      content: isPagesSetup(params)
        ? [
            {
              type: 'text',
              text: tct(
                "This snippet contains an intentional error and can be used as a test to make sure that everything's working as expected. Add it to a [code:functions/customerror.js] file, then access the [code:/customerror] path on your deployment to trigger it.",
                {code: <code />}
              ),
            },
            {
              type: 'code',
              language: 'javascript',
              filename: 'functions/customerror.js',
              code: getPagesVerifySnippet(params),
            },
          ]
        : [
            {
              type: 'text',
              text: tct(
                "This snippet contains an intentional error and can be used as a test to make sure that everything's working as expected. Add the [code:/debug-sentry] route to your worker entry, then access the [code:/debug-sentry] path to trigger it.",
                {code: <code />}
              ),
            },
            {
              type: 'code',
              language: 'typescript',
              filename: 'src/index.ts',
              code: getVerifySnippet(params),
            },
          ],
    },
  ],
  nextSteps: params => {
    const steps = [
      {
        id: 'cloudflare-features',
        name: t('Cloudflare Features'),
        description: t(
          'Learn about our first class integration with the Cloudflare platform.'
        ),
        link: 'https://docs.sentry.io/platforms/javascript/guides/cloudflare/features/',
      },
    ];

    if (params.isLogsSelected) {
      steps.push({
        id: 'logs',
        name: t('Logging Integrations'),
        description: t(
          'Add logging integrations to automatically capture logs from your application.'
        ),
        link: 'https://docs.sentry.io/platforms/javascript/guides/cloudflare/logs/#integrations',
      });
    }

    return steps;
  },
};
