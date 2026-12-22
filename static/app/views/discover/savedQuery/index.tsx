import {IconStar} from '@sentry/icons/star';

import {LinkButton} from '@sentry/scraps/button';
import {Grid} from '@sentry/scraps/layout';

import {Feature} from 'sentry/components/acl/feature';
import {FeatureDisabled} from 'sentry/components/acl/featureDisabled';
import {Hovercard} from 'sentry/components/hovercard';
import {t} from 'sentry/locale';
import type {Organization, SavedQuery} from 'sentry/types/organization';
import {trackAnalytics} from 'sentry/utils/analytics';
import {getDiscoverQueriesUrl} from 'sentry/utils/discover/urls';

const renderDisabled = (p: any) => (
  <Hovercard
    body={
      <FeatureDisabled
        features={p.features}
        hideHelpToggle
        message={t('Discover queries are disabled')}
        featureName={t('Discover queries')}
      />
    }
  >
    {p.children(p)}
  </Hovercard>
);

type Props = {
  organization: Organization;
  queryDataLoading: boolean;
  disabled?: boolean;
  homepageQuery?: SavedQuery;
};

export function SavedQueryButtonGroup({disabled = false, organization}: Props) {
  return (
    <Grid flow="column" align="center" gap="md">
      <Feature
        organization={organization}
        features="discover-query"
        overrideName="feature-disabled:discover-saved-query-create"
        renderDisabled={renderDisabled}
      >
        {({hasFeature}) => (
          <LinkButton
            onClick={() => {
              trackAnalytics('discover_v2.view_saved_queries', {organization});
            }}
            data-test-id="discover2-savedquery-button-view-saved"
            disabled={!hasFeature || disabled}
            size="sm"
            icon={<IconStar isSolid />}
            to={getDiscoverQueriesUrl(organization)}
          >
            {t('Saved Queries')}
          </LinkButton>
        )}
      </Feature>
    </Grid>
  );
}
