import {Fragment} from 'react';
import {css} from '@emotion/react';
import styled from '@emotion/styled';
import {IconClose} from '@sentry/icons/close';
import {IconFix} from '@sentry/icons/fix';
import {IconGraphBar} from '@sentry/icons/graphBar';
import {IconLock} from '@sentry/icons/lock';
import {useMutation} from '@tanstack/react-query';
import missionControl from 'getsentry-images/missionControl.jpg';

import {Button, LinkButton} from '@sentry/scraps/button';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';
import type {ModalRenderProps} from '@sentry/scraps/modal';
import {toast} from '@sentry/scraps/toast';

import {updateOrganization} from 'sentry/actionCreators/organizations';
import {t} from 'sentry/locale';
import type {Organization} from 'sentry/types/organization';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {useOrganization} from 'sentry/utils/useOrganization';

import {trackGetsentryAnalytics} from 'getsentry/utils/trackGetsentryAnalytics';

// oxlint-disable-next-line @sentry/no-default-exports-outside-routes -- Existing lazy import outside routes.
export default function DataConsentModal({closeModal}: ModalRenderProps) {
  const organization = useOrganization();

  const {mutate: updateOrganizationOption, isPending} = useMutation<Organization>({
    mutationFn: () =>
      fetchMutation<Organization>({
        url: getApiUrl('/organizations/$organizationIdOrSlug/data-consent/', {
          path: {organizationIdOrSlug: organization.slug},
        }),
        method: 'PUT',
        data: {aggregatedDataConsent: true},
      }),
    onSuccess: () => {
      closeModal();
      toast.success(t('Updated data consent settings.'));
      updateOrganization({id: organization.id, aggregatedDataConsent: true});
    },
    onError: () => {
      toast.error(t('Failed to update data consent settings.'));
    },
  });

  return (
    <Fragment>
      <Container
        height="200px"
        overflow="hidden"
        radius="md md 0 0"
        // oxlint-disable-next-line react/todo
        css={theme => css`
          margin: -${theme.space['3xl']} -${theme.space['2xl']} 0;

          @container (min-width: ${theme.container['3xl']}) {
            margin-inline: -${theme.space['3xl']};
          }

          background-image: url(${missionControl});
          background-size: cover;
          background-repeat: no-repeat;
          background-position: center;
          clip-path: polygon(100% 0%, 0% 0%, 0% 85%, 15% 75%, 80% 95%, 90% 85%, 100% 85%);
        `}
      />
      <DismissButton
        analyticsEventKey="data_consent_banner.dismissed"
        analyticsEventName="Data Consent Banner: Dismissed"
        size="zero"
        variant="transparent"
        icon={<IconClose size="xs" />}
        aria-label={t('Dismiss')}
        onClick={() => closeModal()}
      />
      <div>
        <Subheader>{t('Less noise, more action')}</Subheader>
        <Title>{t('Help Sentry be more opinionated')}</Title>
        <Body>
          {t(
            "We're working to improve grouping, alert relevance, issue prioritization, and more, and we need your help."
          )}
        </Body>
        <Flex justify="between">
          <ConsentHeader>{t('Data Consent')}</ConsentHeader>
          <LearnMore
            href="https://docs.sentry.io/product/security/ai-ml-policy/"
            onClick={() =>
              trackGetsentryAnalytics('data_consent_modal.learn_more', {organization})
            }
          >
            {t('Learn More')}
          </LearnMore>
        </Flex>

        <ConsentInfo>
          <Flex align="center" gap="2xl">
            <StyledIconWrapper>
              <IconGraphBar size="lg" />
            </StyledIconWrapper>
            <Stack>
              <ConsentLabelHeader>{t('What data do we access?')}</ConsentLabelHeader>
              <ConsentLabelBody>
                {t(
                  'Sentry will access error messages, stack traces, spans, and DOM interactions.'
                )}
              </ConsentLabelBody>
            </Stack>
          </Flex>
          <Divider />
          <Flex align="center" gap="2xl">
            <StyledIconWrapper>
              <IconFix size="lg" />
            </StyledIconWrapper>
            <Stack>
              <ConsentLabelHeader>{t('How do we use it?')}</ConsentLabelHeader>
              <ConsentLabelBody>
                {t(
                  'The data will be used to train and validate models to improve our product.'
                )}
              </ConsentLabelBody>
            </Stack>
          </Flex>
          <Divider />
          <Flex align="center" gap="2xl">
            <StyledIconWrapper>
              <IconLock locked size="lg" />
            </StyledIconWrapper>
            <Stack>
              <ConsentLabelHeader>{t('Where does it go?')}</ConsentLabelHeader>
              <ConsentLabelBody>
                {t(
                  "We store data within Sentry's standard infrastructure. We will not share it with other customers or AI sub-processors without additional consent."
                )}
              </ConsentLabelBody>
            </Stack>
          </Flex>
        </ConsentInfo>
      </div>
      <Flex justify="right" marginTop="2xl" gap="md">
        <Button
          analyticsEventKey="data_consent_modal.maybe_later"
          analyticsEventName="Data Consent Modal: Maybe Later"
          busy={isPending}
          onClick={() => {
            closeModal();
          }}
        >
          {t('Maybe later')}
        </Button>
        <LinkButton
          analyticsEventKey="data_consent_modal.settings"
          analyticsEventName="Data Consent Modal: Settings"
          href={`/settings/${organization.slug}/legal/#aggregatedDataConsent`}
          busy={isPending}
        >
          {t('View Settings')}
        </LinkButton>
        <Button
          analyticsEventKey="data_consent_modal.accepted"
          analyticsEventName="Data Consent Modal: Accepted"
          onClick={() => {
            updateOrganizationOption();
          }}
          variant="primary"
          busy={isPending}
        >
          {t('I agree')}
        </Button>
      </Flex>
    </Fragment>
  );
}

const Title = styled('h3')`
  margin-bottom: ${p => p.theme.space.md};
`;

const Subheader = styled('p')`
  text-transform: uppercase;
  color: ${p => p.theme.tokens.content.promotion};
  font-size: ${p => p.theme.font.size.md};
  font-weight: bold;
  margin-bottom: ${p => p.theme.space.md};
`;

const Body = styled('div')`
  font-size: ${p => p.theme.font.size.lg};
  margin-bottom: ${p => p.theme.space.xl};
`;

const ConsentHeader = styled('p')`
  font-weight: bold;
  color: ${p => p.theme.tokens.content.secondary};
  text-transform: uppercase;
  margin-bottom: ${p => p.theme.space.md};
`;

const ConsentInfo = styled('div')`
  background-color: ${p => p.theme.tokens.background.secondary};
  border-radius: ${p => p.theme.radius.md};
  padding-top: ${p => p.theme.space.lg};
  padding-bottom: ${p => p.theme.space.lg};
`;

const ConsentLabelHeader = styled('div')`
  font-weight: 600;
  font-size: ${p => p.theme.font.size.lg};
`;
const ConsentLabelBody = styled('p')`
  margin-bottom: 0;
  color: ${p => p.theme.tokens.content.secondary};
  font-size: ${p => p.theme.font.size.md};
`;

const StyledIconWrapper = styled('span')`
  margin-left: ${p => p.theme.space['2xl']};
  color: ${p => p.theme.tokens.content.secondary};
`;

const LearnMore = styled(ExternalLink)`
  font-weight: bold;
  text-transform: uppercase;

  &:hover {
    text-decoration: underline;
    /* oxlint-disable-next-line @sentry/scraps/use-semantic-token */
    text-decoration-color: ${p => p.theme.tokens.border.accent.moderate};
  }
`;

const Divider = styled('hr')`
  width: 95%;
  height: 1px;
  background: ${p => p.theme.colors.gray100};
  border: none;
  margin-top: ${p => p.theme.space.lg};
  margin-bottom: ${p => p.theme.space.lg};
`;

const DismissButton = styled(Button)`
  position: absolute;
  top: ${p => p.theme.space.md};
  right: ${p => p.theme.space.md};
  color: ${p => p.theme.tokens.content.secondary};
  z-index: 1;
  background-color: rgba(255, 255, 255, 0.8);
  border-radius: 50%;
`;
