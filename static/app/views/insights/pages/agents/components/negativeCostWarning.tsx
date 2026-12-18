import {InfoText} from '@sentry/scraps/info';

import {ExternalLink} from 'sentry/components/links/externalLink';
import {t, tct} from 'sentry/locale';
import {formatLLMCosts} from 'sentry/views/insights/pages/agents/utils/formatLLMCosts';

export const TOKEN_TROUBLESHOOTING_URL =
  'https://docs.sentry.io/product/agents/costs/#troubleshooting';

interface NegativeCostInfoProps {
  cost: number | string;
}

export function NegativeCostMessage() {
  return tct(
    'Negative costs indicate an error in token count reporting. [link:Follow this guide] to troubleshoot.',
    {link: <ExternalLink href={TOKEN_TROUBLESHOOTING_URL} />}
  );
}

/**
 * Warning indicator for negative LLM costs. Shows the cost value with
 * a warning-styled InfoText tooltip linking to troubleshooting docs.
 */
export function NegativeCostInfo({cost}: NegativeCostInfoProps) {
  return (
    <InfoText
      variant="warning"
      aria-label={t('Negative cost')}
      title={<NegativeCostMessage />}
    >
      {formatLLMCosts(cost)}
    </InfoText>
  );
}
