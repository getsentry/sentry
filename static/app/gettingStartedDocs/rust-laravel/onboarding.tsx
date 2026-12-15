import {ExternalLink} from '@sentry/scraps/link';

import type {
  DocsParams,
  OnboardingConfig,
} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {StepType} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {t, tct} from 'sentry/locale';

const getPublicKey = (dsn: string) =>
  /^[a-z]+:\/\/([^@:]+)@/i.exec(dsn)?.[1] ?? '<your-public-key>';

const getConfigureSnippet = (params: DocsParams) => `
use laravel::Application;
use laravel::foundation::ApplicationBuilder;
use sentry::{ClientInitGuard, ClientOptions};

pub fn configure() -> ApplicationBuilder {
    Application::configure()
        // ...your existing configuration
        .with_services(|app| {
            app.singleton(|_| async {
                let options = ClientOptions::new()
                    .dsn("${params.dsn.public}")
                    .maybe_release(sentry::release_name!());
                Ok(sentry::init(options))
            });
        })
        .booted(|app| async move { app.resolve::<ClientInitGuard>().await.map(drop) })
}`;

const getTracesEnvSnippet = (params: DocsParams) => `
OTEL_EXPORTER_OTLP_TRACES_ENDPOINT=${params.dsn.otlp_traces}
OTEL_EXPORTER_OTLP_TRACES_HEADERS="x-sentry-auth=sentry sentry_key=${getPublicKey(params.dsn.public)}"`;

const verifySnippet = `
use laravel::prelude::*;

pub fn routes(route: &mut Router) {
    // ...your existing routes
    route.get("/debug-sentry", async || -> &'static str {
        panic!("Everything is on fire!")
    });
}`;

export const onboarding: OnboardingConfig = {
  introduction: () =>
    tct(
      'Sentry support for Laravel for Rust is in progress, follow it in [link:getsentry/sentry-rust#1445]. Until then, this setup reports panics in request handlers through the Sentry Rust SDK, and sends request traces through Laravel for Rust’s OpenTelemetry export.',
      {link: <ExternalLink href="https://github.com/getsentry/sentry-rust/issues/1445" />}
    ),
  install: () => [
    {
      type: StepType.INSTALL,
      content: [
        {
          type: 'text',
          text: tct('Add the [code:sentry] crate to your Laravel for Rust app:', {
            code: <code />,
          }),
        },
        {type: 'code', language: 'bash', code: 'cargo add sentry'},
      ],
    },
  ],
  configure: params => [
    {
      type: StepType.CONFIGURE,
      content: [
        {
          type: 'text',
          text: tct(
            'Set up the Sentry SDK in [code:src/app.rs] to report panics. Add the [code:with_services] and [code:booted] calls below to your existing configuration:',
            {code: <code />}
          ),
        },
        {type: 'code', language: 'rust', code: getConfigureSnippet(params)},
        {
          type: 'alert',
          alertType: 'warning',
          text: tct(
            "Don't call [code:sentry::init] at the start of [code:main]. Because of how Laravel for Rust handles panics, Sentry only captures panics in your request handlers when you set up the SDK as shown above.",
            {code: <code />}
          ),
        },
      ],
    },
    {
      title: t('Send Traces (Optional)'),
      content: [
        {
          type: 'text',
          text: tct(
            "Send traces to Sentry's [link:OTLP endpoint] to see how long each request takes. Start by enabling the [code:opentelemetry] feature of [code:laravel-rust]:",
            {
              code: <code />,
              link: <ExternalLink href="https://docs.sentry.io/concepts/otlp/" />,
            }
          ),
        },
        {
          type: 'code',
          language: 'bash',
          code: 'cargo add laravel-rust --features opentelemetry',
        },
        {
          type: 'text',
          text: tct(
            "Then set your project's OTLP traces endpoint and authentication header as environment variables, for example in your [code:.env] file:",
            {code: <code />}
          ),
        },
        {type: 'code', language: 'bash', code: getTracesEnvSnippet(params)},
        {
          type: 'text',
          text: tct(
            'Each request then shows up in Sentry as a transaction named after its route, such as [code:GET /users/{id}]. To send fewer traces, see [link:Laravel for Rust’s sampling docs].',
            {
              code: <code />,
              link: (
                <ExternalLink href="https://laravel.com/rust/docs/tracing#sampling" />
              ),
            }
          ),
        },
      ],
    },
  ],
  verify: () => [
    {
      type: StepType.VERIFY,
      content: [
        {type: 'text', text: t('Add a route that panics:')},
        {type: 'code', language: 'rust', code: verifySnippet},
        {
          type: 'text',
          text: tct(
            'Start your application and open [code:/debug-sentry] in your browser. The panic shows up in Issues, and if you set up traces, the [code:GET /debug-sentry] transaction shows up in Explore > Traces.',
            {code: <code />}
          ),
        },
      ],
    },
  ],
  nextSteps: () => [
    {
      name: t('Limitations'),
      description: t(
        'Learn what this setup does not capture yet, such as errors other than panics and logs.'
      ),
      link: 'https://docs.sentry.io/platforms/rust/guides/laravel-rust/#limitations',
    },
  ],
};
