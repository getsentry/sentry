import {Fragment} from 'react';
import {IconBusiness} from '@sentry/icons/business';
import {IconCheckmark} from '@sentry/icons/checkmark';
import {useQuery} from '@tanstack/react-query';

import {Button, LinkButton} from '@sentry/scraps/button';
import {Heading} from '@sentry/scraps/text';

import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {Panel} from 'sentry/components/panels/panel';
import {PanelBody} from 'sentry/components/panels/panelBody';
import {PanelHeader} from 'sentry/components/panels/panelHeader';
import {t} from 'sentry/locale';
import {useOrganization} from 'sentry/utils/useOrganization';

import {openUpsellModal} from 'getsentry/actionCreators/modal';
import type {Subscription} from 'getsentry/types';
import {DataConsentForm} from 'getsentry/views/legalAndCompliance/dataConsentForm';
import {PolicyRow, PolicyStatusRow} from 'getsentry/views/legalAndCompliance/policyRow';
import {StatusIconWithTooltip} from 'getsentry/views/legalAndCompliance/policyStatus';
import {PanelItemPolicy} from 'getsentry/views/legalAndCompliance/styles';
import {policiesOptions} from 'getsentry/views/legalAndCompliance/useAcceptPolicy';

const KNOWN_POLICIES = new Set([
  'privacy',
  'terms',
  'soc2',
  'dpf-cert',
  'iso-certificate',
  'iso-27001-2022',
  'pentest',
  'soc-2-bridge-letter',
]);

interface TermsProps {
  subscription: Subscription;
}

export function TermsAndConditions({subscription}: TermsProps) {
  const organization = useOrganization();

  const {
    data: policies,
    isPending,
    isError,
    refetch,
  } = useQuery(policiesOptions(subscription));

  if (isPending) {
    return (
      <Panel>
        <PanelHeader>{t('Terms & Conditions')}</PanelHeader>
        <PanelBody>
          <LoadingIndicator />
        </PanelBody>
      </Panel>
    );
  }

  if (isError) {
    return <LoadingError onRetry={refetch} />;
  }

  const otherPolicies = Object.values(policies).filter(
    policy => !KNOWN_POLICIES.has(policy.slug) && policy.standalone
  );

  return (
    <Fragment>
      <Panel>
        <PanelHeader>{t('Terms & Conditions')}</PanelHeader>
        <PanelBody data-test-id="terms-and-conditions">
          {policies.terms && (
            <PolicyRow
              key="terms"
              showUpdated
              showConsentText={false}
              policies={policies}
              policy={policies.terms}
              subscription={subscription}
            />
          )}
          {policies.privacy && (
            <PolicyRow
              key="privacy"
              showUpdated
              showConsentText={false}
              policies={policies}
              policy={policies.privacy}
              subscription={subscription}
            />
          )}
          {!policies.baa && (
            <PanelItemPolicy>
              <div>
                <Heading as="h6" size={{zero: 'lg', xl: 'md'}}>
                  {t('Business Associate Agreement')}
                </Heading>
              </div>
              <div>
                <Button
                  size="sm"
                  variant="primary"
                  icon={<IconBusiness />}
                  onClick={() =>
                    openUpsellModal({organization, source: 'legal_and_compliance.baa'})
                  }
                >
                  {t('Learn More')}
                </Button>
              </div>
            </PanelItemPolicy>
          )}
          {otherPolicies.map(p => (
            <PolicyRow
              key={p.slug}
              policies={policies}
              policy={p}
              subscription={subscription}
            />
          ))}
        </PanelBody>
      </Panel>
      <DataConsentForm />
      <Panel>
        <PanelHeader>{t('Compliance & Security')}</PanelHeader>
        <PanelBody data-test-id="compliance-and-security">
          <PanelItemPolicy>
            <div>
              <Heading as="h6" size={{zero: 'lg', xl: 'md'}}>
                {t('Security Overview')}
              </Heading>
            </div>
            <PolicyStatusRow>
              <StatusIconWithTooltip
                icon={<IconCheckmark size="sm" variant="success" />}
                tooltip="Included with all accounts"
              />
              <LinkButton size="sm" external href="https://sentry.io/security/">
                {t('Review')}
              </LinkButton>
            </PolicyStatusRow>
          </PanelItemPolicy>
          {policies.pentest && (
            <PolicyRow
              key="pentest"
              policies={policies}
              policy={policies.pentest}
              showUpdated
              subscription={subscription}
            />
          )}
          {policies.soc2 && (
            <PolicyRow
              key="soc2"
              policies={policies}
              policy={policies.soc2}
              showUpdated
              subscription={subscription}
            />
          )}
          {policies['soc-2-bridge-letter'] && (
            <PolicyRow
              key="soc-2-bridge-letter"
              policies={policies}
              policy={policies['soc-2-bridge-letter']}
              showUpdated
              subscription={subscription}
            />
          )}
          {policies['dpf-cert'] && (
            <PolicyRow
              key="dpf-cert"
              policies={policies}
              policy={policies['dpf-cert']}
              subscription={subscription}
            />
          )}
          {policies['iso-certificate'] && (
            <PolicyRow
              key="iso-certificate"
              policies={policies}
              policy={policies['iso-certificate']}
              showUpdated
              subscription={subscription}
            />
          )}
          {policies['iso-27001-2022'] && (
            <PolicyRow
              key="iso-27001-2022"
              policies={policies}
              policy={policies['iso-27001-2022']}
              showUpdated
              subscription={subscription}
            />
          )}
        </PanelBody>
      </Panel>
    </Fragment>
  );
}
