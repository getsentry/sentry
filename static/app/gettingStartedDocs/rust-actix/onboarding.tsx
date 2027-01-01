import type {
  DocsParams,
  OnboardingConfig,
} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {StepType} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {t, tct} from 'sentry/locale';
import {getPackageVersion} from 'sentry/utils/gettingStartedDocs/getPackageVersion';

const getInstallSnippet = (params: DocsParams) => `
[dependencies]
actix-web = "4.11.0"
sentry = { version = "${getPackageVersion(params, 'sentry.rust', '0.49.0')}", features = ["actix"] }`;

const getConfigureSnippet = (params: DocsParams) => `
use std::io;

use actix_web::{get, App, Error, HttpRequest, HttpServer};

#[get("/")]
async fn failing(_req: HttpRequest) -> Result<String, Error> {
    Err(io::Error::new(io::ErrorKind::Other, "An error happens here").into())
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
            .send_default_pii(true)
            // Capture all HTTP request bodies, regardless of size
            .max_request_body_size(sentry::MaxRequestBodySize::Always),
    );

    actix_web::rt::System::new().block_on(async {
        HttpServer::new(|| {
            App::new()
                .wrap(
                    sentry::integrations::actix::Sentry::builder()
                        .capture_server_errors(true) // Capture server errors
                        .start_transaction(true) // Start a transaction (Sentry root span) for each request
                        .finish(),
                )
                .service(failing)
        })
        .bind("127.0.0.1:3001")?
        .run()
        .await
    })?;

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
            'To add Sentry with the Actix Web integration to your Rust project, add a new dependency to your [code:Cargo.toml]:',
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
            'Initialize the Sentry SDK, then add the Sentry middleware to your Actix Web app. The middleware should be the first to process each request, so make it the last of your [code:wrap] calls:',
            {code: <code />}
          ),
        },
        {
          type: 'alert',
          alertType: 'warning',
          text: tct(
            'Macros like [tokioMain] and [actixMain] are not supported. Initialize the Sentry SDK before the async runtime starts, as shown below.',
            {
              tokioMain: <code>#[tokio::main]</code>,
              actixMain: <code>#[actix_web::main]</code>,
            }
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
            'The snippet above sets up a service that always fails. Send a request to it, and Sentry captures the error:'
          ),
        },
        {type: 'code', language: 'bash', code: 'curl http://localhost:3001/'},
      ],
    },
  ],
};
