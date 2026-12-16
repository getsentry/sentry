import {ExternalLink} from '@sentry/scraps/link';

import type {
  DocsParams,
  OnboardingConfig,
} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {StepType} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {t, tct} from 'sentry/locale';
import {
  DEFAULT_REPLAY_SAMPLE_RATES,
  type ReplaySampleRates,
} from 'sentry/utils/replays/useReplaySampleRates';

export function getReplaySampleRates({
  replaySampleRates,
}: Pick<DocsParams, 'replaySampleRates'>): ReplaySampleRates {
  return replaySampleRates ?? DEFAULT_REPLAY_SAMPLE_RATES;
}

/**
 * Formats a sample rate as a float literal, such as `0.0` or `1.0`, which typed SDK
 * options in Kotlin or Dart need.
 */
export function formatSampleRate(rate: number): string {
  return Number.isInteger(rate) ? rate.toFixed(1) : String(rate);
}

function getReplaySessionSampleRateComment(sessionSampleRate: number): string {
  if (sessionSampleRate === 0) {
    return "Record replays only for sessions with an error, so your plan's included replays go to errors. Raise this once you add replay volume to also record full sessions.";
  }
  return `This sets the sample rate at ${Math.round(sessionSampleRate * 100)}%. You may want to change it to 100% while in development and then sample at a lower rate in production.`;
}

const ON_ERROR_SAMPLE_RATE_COMMENT =
  "If you're not already sampling the entire session, change the sample rate to 100% when sampling sessions where errors occur.";

/**
 * The Session Replay options of a JavaScript `Sentry.init` call. Leave out the
 * trailing comma when the snippet joins its parts with commas.
 */
export function getReplaySampleRatesConfig(
  params: Pick<DocsParams, 'replaySampleRates'>,
  {
    indent = '      ',
    trailingComma = false,
  }: {indent?: string; trailingComma?: boolean} = {}
): string {
  const {sessionSampleRate, onErrorSampleRate} = getReplaySampleRates(params);
  return `
${indent}// Session Replay
${indent}replaysSessionSampleRate: ${formatSampleRate(sessionSampleRate)}, // ${getReplaySessionSampleRateComment(sessionSampleRate)}
${indent}replaysOnErrorSampleRate: ${formatSampleRate(onErrorSampleRate)}${trailingComma ? ',' : ''} // ${ON_ERROR_SAMPLE_RATE_COMMENT}`;
}

export const getReplayMobileConfigureDescription = ({link}: {link: string}) =>
  tct(
    'The SDK aggressively redacts all text and images by default. You can easily configure the unmasking or masking behavior. Learn more about configuring Session Replay by reading the [link:configuration docs].',
    {link: <ExternalLink href={link} />}
  );

export const getReplayConfigureDescription = ({link}: {link: string}) =>
  tct(
    'Add the following to your SDK config. There are several privacy and sampling options available, all of which can be set using the [code:integrations] constructor. Learn more about configuring Session Replay by reading the [link:configuration docs].',
    {code: <code />, link: <ExternalLink href={link} />}
  );

export const getReplayJsLoaderSdkSetupSnippet = (params: DocsParams) => `
<script>
  Sentry.onLoad(function() {
    Sentry.init({
      integrations: [
        Sentry.replayIntegration(${getReplayConfigOptions(params.replayOptions)}),
      ],${getReplaySampleRatesConfig(params, {trailingComma: true})}
    });
  });
</script>`;

export const getReplayVerifyStep = ({
  replayOnErrorSampleRateName = 'replaysOnErrorSampleRate',
  replaySessionSampleRateName = 'replaysSessionSampleRate',
}: {
  replayOnErrorSampleRateName?: string;
  replaySessionSampleRateName?: string;
} = {}): OnboardingConfig['verify'] => {
  return params => {
    const isOnErrorOnly = getReplaySampleRates(params).sessionSampleRate === 0;
    return [
      {
        type: StepType.VERIFY,
        content: isOnErrorOnly
          ? [
              {
                type: 'text',
                text: t(
                  'To verify your setup, trigger an error in your app. The replay of that session, including the moments before the error, appears on the issue.'
                ),
              },
              {
                type: 'text',
                text: tct(
                  "[codeSampleRate] is [code:0.0], so your plan's included replays go to sessions with an error. Raise it once you add replay volume to also record full sessions, and keep [codeErrorSampleRate] at [code:1.0].",
                  {
                    codeSampleRate: <code>{replaySessionSampleRateName}</code>,
                    codeErrorSampleRate: <code>{replayOnErrorSampleRateName}</code>,
                    code: <code />,
                  }
                ),
              },
            ]
          : [
              {
                type: 'text',
                text: tct(
                  "While you're testing, we recommend that you set [codeSampleRate] to [code:1.0]. This ensures that every user session will be sent to Sentry.",
                  {
                    codeSampleRate: <code>{replaySessionSampleRateName}</code>,
                    code: <code />,
                  }
                ),
              },
              {
                type: 'text',
                text: tct(
                  'Once testing is complete, we recommend lowering this value in production. We still recommend keeping [codeErrorSampleRate] set to [code:1.0].',
                  {
                    codeErrorSampleRate: <code>{replayOnErrorSampleRateName}</code>,
                    code: <code />,
                  }
                ),
              },
            ],
      },
    ];
  };
};

export const getReplaySDKSetupSnippet = ({
  importStatement,
  dsn,
  mask,
  block,
  replaySampleRates,
}: {
  dsn: string;
  importStatement: string;
  block?: boolean;
  mask?: boolean;
  replaySampleRates?: ReplaySampleRates;
}) =>
  `${importStatement}

  Sentry.init({
    dsn: "${dsn}",

    integrations: [
      Sentry.replayIntegration(${getReplayConfigOptions({mask, block})}),
    ],${getReplaySampleRatesConfig({replaySampleRates}, {indent: '    ', trailingComma: true})}
  });`;

export const getReplayConfigOptions = ({
  mask,
  block,
}: {block?: boolean; mask?: boolean} = {}) => {
  if (mask && block) {
    return '';
  }
  if (mask) {
    return `{
          blockAllMedia: false,
        }`;
  }
  if (block) {
    return `{
          maskAllText: false,
        }`;
  }
  return `{
          maskAllText: false,
          blockAllMedia: false,
        }`;
};
