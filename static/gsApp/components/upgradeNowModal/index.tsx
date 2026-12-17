import {css} from '@emotion/react';
import styled from '@emotion/styled';

import {Grid} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';
import type {ModalRenderProps} from '@sentry/scraps/modal';

import {ErrorBoundary} from 'sentry/components/errorBoundary';
import {HighlightModalContainer} from 'sentry/components/highlightModalContainer';
import {List} from 'sentry/components/list';
import {ListItem} from 'sentry/components/list/listItem';
import {t} from 'sentry/locale';
import type {Organization} from 'sentry/types/organization';

import type {Plan, PreviewData, Subscription} from 'getsentry/types';
import type {AM2UpdateSurfaces} from 'getsentry/utils/trackGetsentryAnalytics';

import {ActionButtons} from './actionButtons';
import {PlanTable} from './planTable';
import type {Reservations} from './types';
import {useLogUpgradeNowViewed} from './useLogUpgradeNowViewed';

type Props = ModalRenderProps & {
  organization: Organization;
  plan: Plan;
  previewData: PreviewData;
  reservations: Reservations;
  subscription: Subscription;
  surface: AM2UpdateSurfaces;
  onComplete?: () => void;
};

export function UpgradeNowModal({
  Header,
  onComplete,
  organization,
  plan,
  previewData,
  reservations,
  subscription,
  surface,
}: Props) {
  useLogUpgradeNowViewed({
    hasPriceChange: previewData.billedAmount !== 0,
    organization,
    subscription,
    surface,
  });

  return (
    <HighlightModalContainer>
      <Header title={t('Performance that scales & Session Replay')} visuallyHidden />
      <Grid columns={{zero: '1fr', xl: '1fr auto'}} gap={{xl: '2xl'}} marginBottom="xl">
        <UpsellContent>
          <SubheaderPrimary>{t('Updates to Sentry')}</SubheaderPrimary>
          <Headline>{t('Performance that scales & Session Replay')}</Headline>
          <p>
            {t(
              'Get full visibility into the performance and stability of your application'
            )}
          </p>
          <List symbol="bullet">
            <ListItem>
              <ExternalLink href="https://docs.sentry.io/product/performance/performance-at-scale/">
                {t('Dynamically sample performance events at scale*')}
              </ExternalLink>
            </ListItem>
            <ListItem>{t('Automatically discard health check transactions')}</ListItem>
            <ListItem>
              {t(
                'Video-like reproduction of user sessions to get to the root cause faster.'
              )}
            </ListItem>
          </List>
          <ActionButtons
            onComplete={onComplete}
            organization={organization}
            plan={plan}
            previewData={previewData}
            reservations={reservations}
            subscription={subscription}
            surface={surface}
          />
          <Note>
            {t(
              '* Dynamic sampling kicks in for customers reserving 1M or more performance units a month'
            )}
          </Note>
        </UpsellContent>

        <div>
          <Subheader>{t('Plan Volume')}</Subheader>
          <ErrorBoundary mini>
            <PlanTable
              organization={organization}
              previewData={previewData}
              reservations={reservations}
              subscription={subscription}
            />
          </ErrorBoundary>
        </div>
      </Grid>
    </HighlightModalContainer>
  );
}

const Subheader = styled('h2')`
  text-transform: uppercase;
  font-weight: bold;

  font-size: ${p => p.theme.font.size.sm};
  margin-bottom: ${p => p.theme.space.md};
`;

const SubheaderPrimary = styled(Subheader)`
  color: ${p => p.theme.tokens.content.accent};
`;

const Headline = styled('h1')`
  font-size: ${p => p.theme.font.size.xl};
  font-weight: bold;
  margin: ${p => p.theme.space.md} 0;
`;

const UpsellContent = styled('div')`
  grid-column: 1;
  grid-row: 1;
  font-size: ${p => p.theme.font.size.lg};
`;

const Note = styled('p')`
  color: ${p => p.theme.tokens.content.secondary};
  font-size: ${p => p.theme.font.size.xs};
`;

export const modalCss = css`
  width: 100%;
  max-width: 980px;

  [role='document'] {
    position: relative;
    padding: 80px;
    overflow: hidden;
  }
`;
