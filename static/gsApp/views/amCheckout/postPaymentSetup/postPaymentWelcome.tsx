import {LinkButton} from '@sentry/scraps/button';
import {Container, Stack} from '@sentry/scraps/layout';
import {Heading, Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';
import {useOrganization} from 'sentry/utils/useOrganization';

import type {Plan} from 'getsentry/types';
import {setUpPlanButtonAnalytics} from 'getsentry/views/amCheckout/checkoutSuccessAnalytics';
import {
  CheckoutSuccessChanges,
  getCheckoutSuccessCopy,
  type CheckoutSuccessProps,
} from 'getsentry/views/amCheckout/components/checkoutSuccess';

import {getPostPaymentSetupUrl} from './postPaymentSetupExperiment';

const DESCRIPTION_MAX_WIDTH = '500px';
const RECEIPT_TOP_SPACE = '56px';

interface PostPaymentWelcomeProps extends Pick<
  CheckoutSuccessProps,
  'invoice' | 'previewData'
> {
  basePlan: Plan;
}

/**
 * The test arm's payment success screen: a welcome to the new plan, the way into
 * its setup page, and the receipt.
 */
export function PostPaymentWelcome({
  basePlan,
  invoice,
  previewData,
}: PostPaymentWelcomeProps) {
  const organization = useOrganization();
  const {description} = getCheckoutSuccessCopy({invoice, previewData});

  return (
    <Stack align="center" padding="0 2xl 2xl">
      <Stack align="center" gap="2xl">
        <Stack align="center" gap="xs">
          <Heading as="h1" size="2xl" align="center">
            {t('Welcome to Sentry %s', basePlan.name)}
          </Heading>
          <Container maxWidth={DESCRIPTION_MAX_WIDTH}>
            <Text as="p" size="lg" variant="muted" density="comfortable" align="center">
              {description}
            </Text>
          </Container>
        </Stack>
        <LinkButton
          variant="primary"
          to={getPostPaymentSetupUrl(organization)}
          {...setUpPlanButtonAnalytics}
        >
          {t('Set up my %s plan', basePlan.name)}
        </LinkButton>
      </Stack>
      <Container height={RECEIPT_TOP_SPACE} flexShrink={0} />
      <CheckoutSuccessChanges
        basePlan={basePlan}
        invoice={invoice}
        previewData={previewData}
      />
    </Stack>
  );
}
