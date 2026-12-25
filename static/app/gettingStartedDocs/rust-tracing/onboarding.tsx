import type {
  DocsParams,
  OnboardingConfig,
} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {StepType} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {t, tct} from 'sentry/locale';
import {getPackageVersion} from 'sentry/utils/gettingStartedDocs/getPackageVersion';

const getInstallSnippet = (params: DocsParams) => `
[dependencies]
tracing = "0.1.41"
tracing-subscriber = "0.3.19"
sentry = { version = "${getPackageVersion(params, 'sentry.rust', '0.49.4')}", features = [
  "tracing"
] }
tokio = { version = "1.45.0", features = ["full"] }`;

const getConfigureSnippet = (params: DocsParams) => `
use sentry::integrations::tracing::{LogLayer, SpanLayer};
use sentry::SentryFutureExt;
use tracing_subscriber::filter::LevelFilter;
use tracing_subscriber::prelude::*;

fn main() -> Result<(), Box<dyn std::error::Error>> {
    // Initialize Sentry
    let _guard = sentry::init(
        sentry::ClientOptions::new()
            .dsn("${params.dsn.public}")
            .maybe_release(sentry::release_name!())
            // Capture all traces and spans. Set to a lower value in production
            .traces_sample_rate(1.0)
    );

    // Register the Sentry tracing layers
    tracing_subscriber::registry()
        .with(tracing_subscriber::fmt::layer())
        // Capture INFO, WARN, and ERROR spans as Sentry transactions and spans
        .with(SpanLayer::new().with_filter(LevelFilter::INFO))
        // Capture INFO, WARN, and ERROR events as Sentry logs
        .with(LogLayer::new().with_filter(LevelFilter::INFO))
        .init();

    tokio::runtime::Builder::new_multi_thread()
        .enable_all()
        .build()?
        .block_on(async {
            // Futures should be bound to a Hub
            // Learn more at https://docs.rs/sentry-core/latest/sentry_core/#parallelism-concurrency-and-async
            fail().bind_hub(sentry::Hub::current()).await;
        });

    Ok(())
}

#[tracing::instrument] // Captures a root span (transaction) around this function execution
async fn fail() {
    tracing::info!("Doing work"); // Captured as a log
    let _span = tracing::info_span!("Child span").entered(); // Captures a child span
    tracing::error!("Everything is on fire!"); // Captured as a log, linked to the child span
}`;

export const onboarding: OnboardingConfig = {
  install: params => [
    {
      type: StepType.INSTALL,
      content: [
        {
          type: 'text',
          text: tct(
            'To add Sentry with the [code:tracing] integration to your Rust project, add the necessary dependencies to your [code:Cargo.toml]:',
            {code: <code />}
          ),
        },
        {type: 'code', language: 'toml', code: getInstallSnippet(params)},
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
            'Initialize the Sentry SDK and register the Sentry layers to send [code:tracing] spans and events to Sentry as spans and logs:',
            {code: <code />}
          ),
        },
        {
          type: 'alert',
          alertType: 'warning',
          text: tct(
            'Macros like [tokioMain] are not supported. Initialize the Sentry SDK before the async runtime starts, as shown below.',
            {tokioMain: <code>#[tokio::main]</code>}
          ),
        },
        {type: 'code', language: 'rust', code: getConfigureSnippet(params)},
      ],
    },
  ],
  verify: () => [
    {
      type: StepType.VERIFY,
      content: [
        {
          type: 'text',
          text: t(
            'Run the snippet above. The trace from the instrumented function shows up in Explore > Traces, and the two events show up in Explore > Logs.'
          ),
        },
      ],
    },
  ],
};
