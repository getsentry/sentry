import {css} from '@emotion/react';
import styled from '@emotion/styled';

import type {ModalRenderProps} from '@sentry/scraps/modal';
import {closeModal} from '@sentry/scraps/modal';

import {HighlightModalContainer} from 'sentry/components/highlightModalContainer';
import {t, tn} from 'sentry/locale';
import type {Organization} from 'sentry/types/organization';

import {SubscriptionLoadingFallback} from 'getsentry/components/subscriptionLoadingFallback';
import {useSubscription} from 'getsentry/hooks/useSubscription';
import {getTrialDaysLeft, getTrialLength, isTrial} from 'getsentry/utils/billing';

import {Details} from './details';

type Props = ModalRenderProps & {organization: Organization; source: string};

// oxlint-disable-next-line @sentry/no-default-exports-outside-routes -- Existing lazy import outside routes.
export default function UpsellModal({source, organization, Header}: Props) {
  const subscription = useSubscription({organization});

  if (!subscription) {
    return <SubscriptionLoadingFallback organization={organization} />;
  }

  const canTrial = subscription.canTrial && !isTrial(subscription);
  const title = isTrial(subscription)
    ? t('Your trial is currently active')
    : t('Try the upgrade. Regret less.');
  const headerMessage = isTrial(subscription) ? (
    <div>
      <Subheader>
        {tn(
          'Trial Active - %s Day Left',
          'Trial Active - %s Days Left',
          getTrialDaysLeft(subscription)
        )}
      </Subheader>
      <Headline>{title}</Headline>
    </div>
  ) : (
    <div>
      <Subheader>
        {canTrial
          ? t('%s-day Business Trial', getTrialLength(organization))
          : t('Next stop - Business Plan')}
      </Subheader>
      <Headline>{title}</Headline>
    </div>
  );

  return (
    <HighlightModalContainer>
      <Header title={title} visuallyHidden />
      <div data-test-id="try-business-modal">
        {headerMessage}
        <Details
          source={source}
          subscription={subscription}
          organization={organization}
          onCloseModal={() => closeModal()}
        />
      </div>
    </HighlightModalContainer>
  );
}

const Headline = styled('div')`
  font-size: ${p => p.theme.font.size.xl};
  font-weight: bold;
  margin: ${p => p.theme.space.md} 0;
`;

const Subheader = styled('div')`
  text-transform: uppercase;
  font-weight: bold;
  color: ${p => p.theme.tokens.content.accent};
  font-size: ${p => p.theme.font.size.xs};
`;

export const modalCss = css`
  width: 100%;
  max-width: 980px;

  [role='document'] {
    position: relative;
    padding: 70px 80px;
    overflow: hidden;
  }
`;
