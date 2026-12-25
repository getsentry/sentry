import type {
  DocsParams,
  OnboardingConfig,
} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {StepType} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {t, tct} from 'sentry/locale';
import {getPackageVersion} from 'sentry/utils/gettingStartedDocs/getPackageVersion';

const getInstallSnippet = (params: DocsParams) => `
[dependencies]
axum = "0.8.4"
tower = "0.5.2"
tokio = { version = "1.45.0", features = ["full"] }
sentry = { version = "${getPackageVersion(params, 'sentry.rust', '0.49.0')}", features = ["tower-axum-matched-path"] }`;

const getConfigureSnippet = (params: DocsParams) => `
use axum::{body::Body, http::Request, routing::get, Router};
use sentry::integrations::tower::{NewSentryLayer, SentryHttpLayer};
use std::io;
use tower::ServiceBuilder;

async fn failing() -> () {
    panic!("Everything is on fire!")
}

fn main() -> io::Result<()> {
    let _guard = sentry::init(
        sentry::ClientOptions::new()
            .dsn("${params.dsn.public}")
            .maybe_release(sentry::release_name!())
            // Capture all traces and spans. Set to a lower value in production
            .traces_sample_rate(1.0)
            // Capture user IPs and potentially sensitive headers when using HTTP server integrations
            // see https://docs.sentry.io/platforms/rust/data-management/data-collected for more info
            .send_default_pii(true),
    );

    let app = Router::new().route("/", get(failing)).layer(
        ServiceBuilder::new()
            .layer(NewSentryLayer::<Request<Body>>::new_from_top()) // Bind a new Hub per request, to ensure correct error <> request correlation
            .layer(SentryHttpLayer::new().enable_transaction()), // Start a transaction (Sentry root span) for each request
            // If you're binding the layers directly on the \`Router\`, bind them in the opposite order, otherwise you might run into a memory leak
    );

    tokio::runtime::Builder::new_multi_thread()
        .enable_all()
        .build()?
        .block_on(async {
            let listener = tokio::net::TcpListener::bind("127.0.0.1:3001")
                .await
                .unwrap();
            axum::serve(listener, app.into_make_service())
                .await
                .unwrap();
        });

    Ok(())
}`;

export const onboarding: OnboardingConfig = {
  install: params => [
    {
      type: StepType.INSTALL,
      content: [
        {
          type: 'text',
          text: tct(
            'To add Sentry with the [code:axum] integration to your Rust project, add a new dependency to your [code:Cargo.toml]:',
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
            'Initialize the Sentry SDK, then add the Sentry layers to your [code:axum] router. The integration works with any crate based on [code:tower], not just [code:axum]:',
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
            'The snippet above sets up a service that always panics. Send a request to it, and Sentry captures the panic:'
          ),
        },
        {type: 'code', language: 'bash', code: 'curl http://localhost:3001/'},
      ],
    },
  ],
};
