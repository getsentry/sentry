import {ClassNames} from '@emotion/react';
import styled from '@emotion/styled';
import {IconBusiness} from '@sentry/icons/business';

import {Feature} from 'sentry/components/acl/feature';

import {PowerFeatureHovercard} from 'getsentry/components/powerFeatureHovercard';
import {useSubscription} from 'getsentry/hooks/useSubscription';

const SSO = 'sso';
const ALLOCATIONS = 'allocations-upsell';
const TEAM_ROLES = 'team-roles-upsell';

const TABLE_ITEMS = [TEAM_ROLES];

/**
 * This maps the IDs of the labels over to a configuration determining how the
 * tooltip should be represented.
 *
 *   {
 *     # partial indicates that this item does not strictly require a the
 *     # features to function, but will work in some way *better* with the
 *     # features. Thus "partial" support.
 *     partial: false,
 *
 *     # The list of plan features required for this functionality.
 *     features: [...]
 *   }
 */
const POWER_FEATURE_CONFIG = [
  {id: SSO, features: ['sso-saml2'], partial: true},
  {id: ALLOCATIONS, features: ['spend-allocations'], partial: false},
  {id: TEAM_ROLES, features: ['team-roles'], partial: false},
];

type Props = {children: React.ReactNode; id?: string};

export function LabelWithPowerIcon({children, id}: Props) {
  const subscription = useSubscription();
  const config = POWER_FEATURE_CONFIG.find(c => c.id === id);

  // Render the label right away while the subscription loads, so navigation
  // labels don't pop in after the rest of the sidebar. The power icon follows.
  if (!config || !subscription?.plan || subscription.planDetails?.isEnterprise) {
    return children;
  }

  const {partial, features} = config;
  const leftAligned = TABLE_ITEMS.includes(config.id);

  const renderDisabled = () => (
    <StyledLabel leftAligned={leftAligned}>
      {children}
      <ClassNames>
        {({css}) => (
          <PowerFeatureHovercard
            {...{id: config.id, partial, features}}
            containerClassName={css`
              display: flex;
              align-items: center;
            `}
            containerDisplayMode="inline-flex"
          >
            <IconBusiness data-test-id="power-icon" />
          </PowerFeatureHovercard>
        )}
      </ClassNames>
    </StyledLabel>
  );

  return (
    <Feature features={features} renderDisabled={renderDisabled}>
      {children}
    </Feature>
  );
}

const StyledLabel = styled('div')<{leftAligned?: boolean}>`
  display: flex;
  align-items: center;
  justify-content: ${p => (p.leftAligned ? 'flex-start' : 'space-between')};
  width: 100%;

  > :last-child {
    margin-left: ${p => p.theme.space.md};
  }
`;
