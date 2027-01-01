import styled from '@emotion/styled';
import {IconLock} from '@sentry/icons/lock';

import {Tag} from '@sentry/scraps/badge';
import {Button} from '@sentry/scraps/button';
import {Container} from '@sentry/scraps/layout';

import {Access} from 'sentry/components/acl/access';
import {Feature} from 'sentry/components/acl/feature';
import {FeatureDisabled} from 'sentry/components/acl/featureDisabled';
import {Hovercard} from 'sentry/components/hovercard';
import {PanelItem} from 'sentry/components/panels/panelItem';
import {t} from 'sentry/locale';
import type {AuthProvider} from 'sentry/types/auth';
import type {FeatureDisabledOverrides} from 'sentry/types/overrides';
import {descopeFeatureName} from 'sentry/utils';

type RenderInstallButtonProps = {
  hasFeature: boolean;
  /**
   * We pass the provider so that it may be passed into any hook provided
   * callbacks.
   */
  provider: AuthProvider;
};

type LockedFeatureProps = {
  features: string[];
  provider: AuthProvider;
  className?: string;
};

type Props = {active: boolean; provider: AuthProvider};

export function ProviderItem({provider, active}: Props) {
  const renderDisabledLock = (p: LockedFeatureProps) => (
    <LockedFeature provider={p.provider} features={p.features} />
  );

  // Setting up a provider chooses the identity provider the organization trusts, which
  // needs org:admin on the server.
  const defaultRenderInstallButton = ({hasFeature}: RenderInstallButtonProps) => (
    <Access access={['org:admin']}>
      {({hasAccess}) => (
        <Button
          type="submit"
          name="provider"
          size="sm"
          value={provider.key}
          disabled={!hasFeature || !hasAccess}
          tooltipProps={{
            title: hasAccess ? undefined : t('Only organization owners can set up SSO.'),
          }}
        >
          {t('Configure')}
        </Button>
      )}
    </Access>
  );

  // TODO(epurkhiser): We should probably use a more explicit override name,
  // instead of just the feature names (sso-basic, sso-saml2, etc).
  const featureKey = provider.requiredFeature;
  const overrideName = featureKey
    ? (`feature-disabled:${descopeFeatureName(featureKey)}` as keyof FeatureDisabledOverrides)
    : null;

  const featureProps = overrideName ? {overrideName} : {};

  const getProviderDescription = (providerName: any) => {
    if (providerName === 'SAML2') {
      return t(
        'your preferred SAML2 compliant provider like Ping Identity, Google SAML, Keycloak, or VMware Identity Manager'
      );
    }

    if (providerName === 'Google') {
      return t('Google (OAuth)');
    }

    return providerName;
  };

  return (
    <Feature
      {...featureProps}
      features={[featureKey].filter(Boolean)}
      renderDisabled={({children, ...props}) =>
        typeof children === 'function' &&
        // TODO(ts): the Feature component isn't correctly templatized to allow
        // for custom props in the renderDisabled function
        children({...props, renderDisabled: renderDisabledLock as any})
      }
    >
      {({hasFeature, features, renderDisabled, renderInstallButton}) => (
        <PanelItem center>
          <ProviderInfo>
            <ProviderLogo
              className={`provider-logo ${provider.name
                .replace(/\s/g, '-')
                .toLowerCase()}`}
            />
            <div>
              <ProviderName>{provider.name}</ProviderName>
              <ProviderDescription>
                {t(
                  'Enable your organization to sign in with %s.',
                  getProviderDescription(provider.name)
                )}
              </ProviderDescription>
            </div>
          </ProviderInfo>

          <Container flex="1">
            {!hasFeature &&
              // renderDisabled is overridden by renderDisabled above
              (renderDisabled as typeof renderDisabledLock)({provider, features})}
          </Container>

          <div>
            {active ? (
              <ActiveIndicator>{t('Active')}</ActiveIndicator>
            ) : (
              // renderInstallButton is overridden by renderDisabled above
              (
                (renderInstallButton as typeof defaultRenderInstallButton) ??
                defaultRenderInstallButton
              )({provider, hasFeature})
            )}
          </div>
        </PanelItem>
      )}
    </Feature>
  );
}

const ProviderInfo = styled('div')`
  flex: 1;
  display: grid;
  grid-template-columns: max-content 1fr;
  gap: ${p => p.theme.space.xl};
`;

const ProviderLogo = styled('div')`
  height: 36px;
  width: 36px;
  border-radius: ${p => p.theme.radius['2xs']};
  margin-right: 0;
  top: auto;
`;

const ProviderName = styled('div')`
  font-weight: ${p => p.theme.font.weight.sans.medium};
`;

const ProviderDescription = styled('div')`
  font-size: ${p => p.theme.font.size.sm};
  color: ${p => p.theme.tokens.content.secondary};
`;

const ActiveIndicator = styled('div')`
  background: ${p => p.theme.colors.green400};
  color: ${p => p.theme.colors.white};
  padding: ${p => p.theme.space.md} ${p => p.theme.space.lg};
  border-radius: 2px;
  font-size: 0.8em;
`;

const DisabledHovercard = styled(Hovercard)`
  width: 350px;
`;

function LockedFeature({provider, features, className}: LockedFeatureProps) {
  return (
    <DisabledHovercard
      containerClassName={className}
      body={
        <FeatureDisabled
          features={features}
          hideHelpToggle
          message={t('%s SSO is disabled.', provider.name)}
          featureName={t('SSO Auth')}
        />
      }
    >
      <Tag variant="muted" role="status" icon={<IconLock locked />}>
        {t('disabled')}
      </Tag>
    </DisabledHovercard>
  );
}
