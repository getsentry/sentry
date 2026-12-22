import {ExternalLink} from '@sentry/scraps/link';

import type {
  DocsParams,
  OnboardingConfig,
} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {StepType} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {t, tct} from 'sentry/locale';

const getPublicKey = (dsn: string) =>
  /^[a-z]+:\/\/([^@:]+)@/i.exec(dsn)?.[1] ?? '<your-public-key>';

const installSnippet = `
go get github.com/getsentry/sentry-go
go get github.com/getsentry/sentry-go/slog
go get github.com/getsentry/sentry-go/otel`;

const getDsnEnvSnippet = (params: DocsParams) => `
SENTRY_DSN=${params.dsn.public}`;

const sentrySnippet = `
package bootstrap

import (
	"context"
	"log/slog"
	"time"

	"github.com/getsentry/sentry-go"
	sentryotel "github.com/getsentry/sentry-go/otel"
	sentryslog "github.com/getsentry/sentry-go/slog"
	"go.laravel.com/config"
	"go.laravel.com/web"
)

// sentryLogHandler initializes the Sentry SDK and sends the application's logs to Sentry.
func sentryLogHandler(next slog.Handler, env *config.Env) (slog.Handler, error) {
	err := sentry.Init(sentry.ClientOptions{
		Dsn:         env.String("SENTRY_DSN", ""),
		Environment: env.String("APP_ENV", "production"),
		// Links errors and logs to Laravel's OpenTelemetry traces.
		Integrations: func(integrations []sentry.Integration) []sentry.Integration {
			return append(integrations, sentryotel.NewOtelIntegration())
		},
	})
	if err != nil {
		return nil, err
	}

	handler := sentryslog.Option{
		LogLevel: []slog.Level{slog.LevelInfo, slog.LevelWarn, slog.LevelError},
	}.NewSentryHandler(context.Background())

	return slog.NewMultiHandler(next, web.LogHandler(sentryHubHandler{handler})), nil
}

// sentryHubHandler links logs to their trace by adding a hub to contexts that lack one.
type sentryHubHandler struct{ slog.Handler }

func (h sentryHubHandler) Handle(ctx context.Context, record slog.Record) error {
	if !sentry.HasHubOnContext(ctx) {
		ctx = sentry.SetHubOnContext(ctx, sentry.CurrentHub())
	}

	return h.Handler.Handle(ctx, record)
}

func (h sentryHubHandler) WithAttrs(attrs []slog.Attr) slog.Handler {
	return sentryHubHandler{h.Handler.WithAttrs(attrs)}
}

func (h sentryHubHandler) WithGroup(name string) slog.Handler {
	return sentryHubHandler{h.Handler.WithGroup(name)}
}

// sentryMiddleware gives each request its own Sentry hub.
type sentryMiddleware struct{}

func (sentryMiddleware) Handle(r *web.Request, next web.Next) *web.Response {
	hub := sentry.CurrentHub().Clone()
	hub.Scope().SetRequest(r.Request)

	return next(r.WithContext(sentry.SetHubOnContext(r.Context(), hub)))
}

// reportError sends server errors and recovered panics to Sentry.
func reportError(ctx context.Context, err error) {
	hub := sentry.GetHubFromContext(ctx)
	if hub == nil {
		// Jobs, commands, and scheduled tasks don't pass through the middleware.
		hub = sentry.CurrentHub().Clone()
	}

	hub.Client().CaptureException(err, &sentry.EventHint{Context: ctx}, hub.Scope())

	if _, ok := ctx.(*web.Request); !ok {
		// A failed command exits the process before the deferred flush in main.go runs.
		hub.Flush(2 * time.Second)
	}
}`;

const optionsSnippet = `
func Options() laravel.Options {
	return laravel.Options{
		// ...your existing options
		LogHandler: sentryLogHandler,
		Errors:     web.Errors{Report: reportError},
		Middleware: func(m *laravel.Middleware, cfg *config.Config) {
			// ...your existing middleware
			m.Global.Prepend(sentryMiddleware{})
		},
	}
}`;

const mainSnippet = `
func main() {
	// Flush buffered events before the program terminates.
	// Set the timeout to the maximum duration the program can afford to wait.
	defer sentry.Flush(2 * time.Second)

	laravel.Run(bootstrap.Options())
}`;

const getTracesEnvSnippet = (params: DocsParams) => `
OTEL_EXPORTER_OTLP_TRACES_ENDPOINT=${params.dsn.otlp_traces}
OTEL_EXPORTER_OTLP_TRACES_HEADERS="x-sentry-auth=sentry sentry_key=${getPublicKey(params.dsn.public)}"`;

const verifySnippet = `
func Web(route *routing.Router, cfg *config.Config) {
	// ...your existing routes
	route.Get("/debug-sentry", func(r *web.Request) *web.Response {
		slog.InfoContext(r, "Testing Sentry")

		return web.Fail(errors.New("Sentry test error"))
	})
}`;

export const onboarding: OnboardingConfig = {
  introduction: () =>
    tct(
      'Sentry support for Laravel for Go is in progress. Follow it in [link:getsentry/sentry-go#1572]. Until then, this setup reports errors through Laravel’s error hook, sends logs through the [code:sentryslog] handler, and sends traces through Laravel’s OpenTelemetry export.',
      {
        code: <code />,
        link: <ExternalLink href="https://github.com/getsentry/sentry-go/issues/1572" />,
      }
    ),
  install: () => [
    {
      type: StepType.INSTALL,
      content: [
        {
          type: 'text',
          text: t('Install the Sentry Go SDK and its slog and OpenTelemetry packages:'),
        },
        {type: 'code', language: 'bash', code: installSnippet},
      ],
    },
  ],
  configure: params => [
    {
      type: StepType.CONFIGURE,
      content: [
        {
          type: 'text',
          text: tct('Add your DSN to your [code:.env] file:', {code: <code />}),
        },
        {type: 'code', language: 'bash', code: getDsnEnvSnippet(params)},
        {
          type: 'text',
          text: tct(
            'Laravel builds its logger before the rest of your application and passes your [code:.env] values to the [code:LogHandler] function, so that’s where you initialize the SDK. Create [code:bootstrap/sentry.go]:',
            {code: <code />}
          ),
        },
        {type: 'code', language: 'go', code: sentrySnippet},
        {
          type: 'text',
          text: tct(
            'Register the three functions in your options in [code:bootstrap/app.go]:',
            {code: <code />}
          ),
        },
        {type: 'code', language: 'go', code: optionsSnippet},
        {
          type: 'text',
          text: tct(
            'Then flush buffered events when your application stops, in [code:main.go]:',
            {code: <code />}
          ),
        },
        {type: 'code', language: 'go', code: mainSnippet},
        {
          type: 'alert',
          alertType: 'info',
          text: tct(
            'When a console command fails, [code:laravel.Run] exits without running deferred calls. That’s why [code:reportError] flushes itself for errors from commands, jobs, and scheduled tasks.',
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
            "Laravel traces requests, console commands, queued jobs, scheduled tasks, database queries, cache operations, and outgoing HTTP requests with OpenTelemetry. To send those traces to Sentry's [link:OTLP endpoint], set your project's OTLP traces endpoint and authentication header in your [code:.env] file:",
            {
              code: <code />,
              link: <ExternalLink href="https://docs.sentry.io/concepts/otlp/" />,
            }
          ),
        },
        {type: 'code', language: 'bash', code: getTracesEnvSnippet(params)},
        {
          type: 'text',
          text: tct(
            'The [code:sentryotel] integration links the errors and logs the SDK captures to the trace they happened in.',
            {code: <code />}
          ),
        },
      ],
    },
  ],
  verify: () => [
    {
      type: StepType.VERIFY,
      content: [
        {
          type: 'text',
          text: tct(
            'Add a route that logs a message and fails, in [code:routes/web.go]:',
            {code: <code />}
          ),
        },
        {type: 'code', language: 'go', code: verifySnippet},
        {
          type: 'text',
          text: tct(
            'Start your application with [code:laravel dev] and open [code:http://127.0.0.1:8000/debug-sentry] in your browser. The error shows up in Issues, and the log message in Explore > Logs.',
            {code: <code />}
          ),
        },
      ],
    },
  ],
  nextSteps: () => [
    {
      name: t('Usage'),
      description: t(
        'Learn how to use the request’s Sentry hub in your handlers and middleware.'
      ),
      link: 'https://docs.sentry.io/platforms/go/guides/laravel/#usage',
    },
  ],
};
