import {Fragment, useCallback, useMemo} from 'react';
import {css} from '@emotion/react';

import {Button, LinkButton} from '@sentry/scraps/button';
import {Flex, Stack} from '@sentry/scraps/layout';
import type {ModalRenderProps} from '@sentry/scraps/modal';
import {Text} from '@sentry/scraps/text';

import {fetchGuides} from 'sentry/actionCreators/guides';
import {ModalTask} from 'sentry/components/onboardingWizard/modalTask';
import {t} from 'sentry/locale';
import {
  OnboardingDrawerKey,
  OnboardingDrawerStore,
} from 'sentry/stores/onboardingDrawerStore';
import {trackAnalytics} from 'sentry/utils/analytics';
import {useNavigate} from 'sentry/utils/useNavigate';
import {useOrganization} from 'sentry/utils/useOrganization';

// tour is a string that tells which tour the user is completing in the walkthrough
type Props = ModalRenderProps & {tour: string};

// oxlint-disable-next-line @sentry/no-default-exports-outside-routes -- Existing lazy import outside routes.
export default function DemoEndingModal({tour, closeModal, Header}: Props) {
  const navigate = useNavigate();
  const org = useOrganization();

  const {cardTitle, body, path} = useMemo(() => {
    switch (tour) {
      case 'issues':
        return {
          cardTitle: t('Issues Tour'),
          body: t(
            'Thank you for completing the Issues tour. Learn about other Sentry features by starting another tour.'
          ),
          guides: ['issues_v3', 'issue_stream_v3'],
          path: `/organizations/${org.slug}/issues/`,
        };

      case 'performance':
        return {
          cardTitle: t('Performance Tour'),
          body: t(
            'Thank you for completing the Performance tour. Learn about other Sentry features by starting another tour.'
          ),
          guides: ['performance', 'transaction_summary', 'transaction_details_v2'],
          path: `/organizations/${org.slug}/performance/`,
        };

      case 'releases':
        return {
          cardTitle: t('Releases Tour'),
          body: t(
            'Thank you for completing the Releases tour. Learn about other Sentry features by starting another tour.'
          ),
          guides: ['releases_v2', 'react-release', 'release-details_v2'],
          path: `/organizations/${org.slug}/releases/`,
        };

      case 'tabs':
        return {
          cardTitle: t('Check out the different tabs'),
          body: t(
            'Thank you for checking out the different tabs. Learn about other Sentry features by starting another tour.'
          ),
          guides: ['sidebar_v2'],
          path: `/organizations/${org.slug}/projects/`,
        };

      default:
        return {cardTitle: '', body: '', guides: [''], path: ''};
    }
  }, [org.slug, tour]);

  const navigation = useCallback(() => {
    navigate(path);
  }, [path, navigate]);

  function handleRestart() {
    trackAnalytics('growth.end_modal_restart_tours', {organization: null});

    closeModal?.();

    fetchGuides();

    navigation();
  }

  const handleMoreTours = () => {
    closeModal?.();
    OnboardingDrawerStore.toggle(OnboardingDrawerKey.ONBOARDING_WIZARD);
    trackAnalytics('growth.end_modal_more_tours', {organization: null});
  };

  return (
    <Fragment>
      <Header title={t('Tour Complete')} />
      <Stack gap="xl" align="center">
        <ModalTask title={cardTitle} />
        <Text as="p" size="lg" align="center">
          {body}
        </Text>
        <Stack gap="md">
          <LinkButton
            variant="primary"
            external
            href="https://sentry.io/signup/"
            onClick={() => {
              trackAnalytics('growth.end_modal_signup', {organization: null});
            }}
          >
            {t('Sign up for Sentry')}
          </LinkButton>
          <Flex gap="sm" justify="center">
            <Button onClick={handleMoreTours}>{t('More Tours')}</Button>
            <Button onClick={handleRestart}>{t('Restart Tour')}</Button>
          </Flex>
        </Stack>
      </Stack>
    </Fragment>
  );
}

export const modalCss = css`
  width: 100%;
  max-width: 500px;
`;
