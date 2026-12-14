import emptyStateImg from 'sentry-images/spot/performance-waiting-for-span.svg';

import {LinkButton} from '@sentry/scraps/button';
import {CodeBlock} from '@sentry/scraps/codeBlock';
import {Image} from '@sentry/scraps/image';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Heading, Text} from '@sentry/scraps/text';

import {Panel} from 'sentry/components/panels/panel';
import {t} from 'sentry/locale';

const DOCS_URL = 'https://docs.sentry.io/product/insights/frontend/web-vitals/';

const CODE_SNIPPET = `import * as Sentry from '@sentry/browser';

Sentry.init({
  dsn: '__YOUR_DSN__',
  integrations: [Sentry.browserTracingIntegration()],
  tracesSampleRate: 1.0,
});`;

export function WebVitalMetricsOnboarding() {
  return (
    <Panel>
      <Flex justify="center">
        <Flex padding="xl" align="center" wrap="wrap-reverse" gap="3xl" maxWidth="1000px">
          <Stack gap="xl" flex="5" align="start">
            <Heading as="h3" size="xl">
              {t('Monitor Web Vitals')}
            </Heading>

            <Text as="p" size="md">
              {t(
                'Track LCP, INP, CLS, FCP, and TTFB for real page loads, with a performance score for each page. Enable browser tracing to start collecting data.'
              )}
            </Text>

            <CodeBlock language="javascript">{CODE_SNIPPET}</CodeBlock>

            <Text as="p" size="sm" variant="muted">
              {t('Data appears after the first page load is recorded.')}
            </Text>

            <LinkButton variant="primary" external href={DOCS_URL}>
              {t('Read the Docs')}
            </LinkButton>
          </Stack>

          <Flex flex="3" justify="center">
            <Image src={emptyStateImg} alt="" width="100%" />
          </Flex>
        </Flex>
      </Flex>
    </Panel>
  );
}
