import {Fragment, useCallback, useEffect, useMemo, useRef, useState} from 'react';
import {useLocation} from 'react-router';
import * as Sentry from '@sentry/react';
import {skipToken, useQuery} from '@tanstack/react-query';
import {useQueryStates} from 'nuqs';

import {Alert} from '@sentry/scraps/alert';
import {Button} from '@sentry/scraps/button';
import type {SelectOption} from '@sentry/scraps/compactSelect';
import {Stack} from '@sentry/scraps/layout';
import {singleLineRenderer} from '@sentry/scraps/markdown';
import {Select} from '@sentry/scraps/select';
import {Heading, Text} from '@sentry/scraps/text';
import {toast} from '@sentry/scraps/toast';

import {FieldGroup} from 'sentry/components/forms/fieldGroup';
import {IdBadge} from 'sentry/components/idBadge';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {NarrowLayout} from 'sentry/components/narrowLayout';
import {
  getPipelineDefinition,
  type ProvidersByType,
} from 'sentry/components/pipeline/registry';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {TextCopyInput} from 'sentry/components/textCopyInput';
import {t, tct} from 'sentry/locale';
import {ConfigStore} from 'sentry/stores/configStore';
import type {Integration, IntegrationProvider} from 'sentry/types/integrations';
import type {Organization} from 'sentry/types/organization';
import {generateOrgSlugUrl} from 'sentry/utils';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {useAddIntegration} from 'sentry/utils/integrations/useAddIntegration';
import {getIntegrationFeatureGate} from 'sentry/utils/integrationUtil';
import {testableWindowLocation} from 'sentry/utils/testableWindowLocation';
import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';
import {parseAsSingleScalar} from 'sentry/utils/url/parseAsSingleScalar';
import * as qs from 'sentry/utils/url/qs';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useParams} from 'sentry/utils/useParams';
import {RouteError} from 'sentry/views/routeError';
import {IntegrationLayout} from 'sentry/views/settings/organizationIntegrations/detailedView/integrationLayout';

import {GitHubInstallationCallout} from './gitHubInstallationCallout';

const integrationLinkParsers = {
  // GitHub installs forwarded here from `/extensions/external-install/...`
  // carry `installationId` in the query string.
  installationId: parseAsSingleScalar,
  next: parseAsSingleScalar,
  installationReceipt: parseAsSingleScalar,
  code: parseAsSingleScalar,
  guild_id: parseAsSingleScalar,
  signed_params: parseAsSingleScalar,
  targetId: parseAsSingleScalar,
  // Bitbucket Forge links name the organization they were made for.
  organization: parseAsSingleScalar,
};

// Providers whose install links carry a single signed `signed_params` blob.
const SIGNED_PARAMS_PROVIDERS = new Set(['msteams', 'jira', 'bitbucket']);

// Organization slugs, including older ones with underscores.
const ORG_SLUG_PATTERN = /^[a-zA-Z0-9][\w-]*$/;

/**
 * Landing page that completes an integration install initiated from a
 * third-party "app directory" or marketplace listing. After the user authorizes
 * on the provider side, the provider redirects here so the user can pick which
 * Sentry organization the install should land in, and then the install
 * pipeline is driven with the params the provider supplied.
 *
 * Provider-initiated entry points handled here:
 *
 *  - GitHub
 *    `/extensions/github/link/?installationId=...` (redirected from
 *    `/extensions/external-install/github/:installationId`). Drives the
 *    pipeline with `gitHubAppListingParams`.
 *
 *  - Discord
 *    `/extensions/discord/link/?code=...&guild_id=...` (redirected from
 *    `/extensions/discord/configure/`). Drives the pipeline with
 *    `discordAppDirectoryParams`.
 *
 *  - Microsoft Teams
 *    `/extensions/msteams/link/?signed_params=...` (redirected from
 *    `/extensions/msteams/configure/`). Drives the pipeline with
 *    `signedInstallParams`.
 *
 *  - Jira
 *    `/extensions/jira/link/?signed_params=...` (redirected from
 *    `/extensions/jira/configure/`). Drives the pipeline with
 *    `signedInstallParams`.
 *
 *  - Bitbucket (Forge app)
 *    `/extensions/bitbucket/link/?signed_params=...&organization=...` (linked
 *    from the Sentry page in a Bitbucket workspace's settings). The link names
 *    the organization, so there's no picker: the page makes it the active
 *    organization and opens the pipeline's confirm step right away, driven with
 *    `signedInstallParams`. A link that doesn't name an organization (in
 *    `organization` or the org subdomain) or has no `signed_params` shows an
 *    error.
 *
 *  - Vercel
 *    `/extensions/vercel/link/...` (redirected from
 *    `/extensions/vercel/configure/`). Drives the pipeline with
 *    `vercelParams`.
 *
 *  - Azure DevOps (VSTS Marketplace)
 *    `/extensions/vsts/link/?targetId=...` (redirected from
 *    `/extensions/vsts/configure/`). Drives the `vsts` pipeline with
 *    `vstsParams`.
 *
 * Every install routes through the API-driven pipeline modal. Providers without
 * provider-supplied params just start the flow with no `urlParams`. A provider
 * with no registered pipeline is treated as an invalid flow: the error is
 * reported to Sentry and an inline error is shown instead of an install button.
 */
export default function IntegrationOrganizationLink() {
  const location = useLocation();
  const {integrationSlug} = useParams<{integrationSlug: string}>();
  const [
    {
      installationId,
      next: nextParam,
      installationReceipt,
      code,
      guild_id: guildId,
      signed_params: signedParams,
      targetId,
      organization: organizationParam,
    },
  ] = useQueryStates(integrationLinkParsers);
  // Bitbucket links come from the Forge app's settings page, which names the
  // organization. The pipeline still only links the organization it signed.
  const isBitbucketLink = integrationSlug === 'bitbucket';
  const linkOrgSlug = isBitbucketLink
    ? (organizationParam ?? ConfigStore.get('customerDomain')?.subdomain ?? null)
    : null;
  // The organization param isn't signed, and the page can redirect to the
  // organization's subdomain, so it must be a slug and nothing else.
  const bitbucketLinkOrgSlug =
    linkOrgSlug !== null && ORG_SLUG_PATTERN.test(linkOrgSlug) ? linkOrgSlug : null;
  const isInvalidBitbucketLink =
    isBitbucketLink && (signedParams === null || bitbucketLinkOrgSlug === null);
  // The pipeline modal runs in the active organization.
  const activeOrganization = useOrganization({allowNull: true});
  const [selectedOrgSlug, setSelectedOrgSlug] = useState<string | null>(null);

  const {
    data: organizations = [],
    isPending: isPendingOrganizations,
    error: organizationsError,
  } = useQuery(apiOptions.as<Organization[]>()('/organizations/', {staleTime: Infinity}));

  const hasSelectedOrg = !!selectedOrgSlug;
  const organizationQuery = useQuery(
    apiOptions.as<Organization>()('/organizations/$organizationIdOrSlug/', {
      path: hasSelectedOrg ? {organizationIdOrSlug: selectedOrgSlug} : skipToken,
      query: {include_feature_flags: 1},
      staleTime: Infinity,
    })
  );
  const organization = organizationQuery.data ?? null;
  useEffect(() => {
    if (hasSelectedOrg && organizationQuery.error) {
      toast.error(t('Failed to retrieve organization details'));
    }
  }, [hasSelectedOrg, organizationQuery.error]);

  const providerQuery = useQuery(
    apiOptions.as<{providers: IntegrationProvider[]}>()(
      '/organizations/$organizationIdOrSlug/config/integrations/',
      {
        path: hasSelectedOrg ? {organizationIdOrSlug: selectedOrgSlug} : skipToken,
        query: {provider_key: integrationSlug},
        staleTime: Infinity,
      }
    )
  );

  const provider = providerQuery.data?.providers[0] ?? null;

  useEffect(() => {
    const hasEmptyProvider = !provider && !providerQuery.isPending;
    if (hasSelectedOrg && (providerQuery.error || hasEmptyProvider)) {
      toast.error(t('Failed to retrieve integration details'));
    }
  }, [hasSelectedOrg, providerQuery.error, providerQuery.isPending, provider]);

  // These two queries are recomputed when an organization is selected
  const isPendingSelection =
    hasSelectedOrg && (organizationQuery.isPending || providerQuery.isPending);

  const selectOrganization = useCallback(
    (orgSlug: string) => {
      const customerDomain = ConfigStore.get('customerDomain');
      // redirect to the org if it's different than the org being selected
      if (customerDomain?.subdomain && orgSlug !== customerDomain?.subdomain) {
        const urlWithQuery = generateOrgSlugUrl(orgSlug) + location.search;
        testableWindowLocation.assign(urlWithQuery);
        return;
      }
      // otherwise proceed as normal
      setSelectedOrgSlug(orgSlug);
    },
    [location.search]
  );

  useEffect(() => {
    // A Bitbucket link names its organization; see below.
    if (isBitbucketLink) {
      return;
    }
    // If only one organization, select it and redirect
    if (organizations.length === 1) {
      // oxlint-disable-next-line react/set-state-in-effect
      selectOrganization(organizations[0]!.slug);
    }
    // Now, check the subdomain and use that org slug if it exists
    const customerDomain = ConfigStore.get('customerDomain');
    if (customerDomain?.subdomain) {
      selectOrganization(customerDomain.subdomain);
    }
    // oxlint-disable-next-line react/exhaustive-effect-dependencies
  }, [organizations, location.search, selectOrganization, isBitbucketLink]);

  useEffect(() => {
    if (bitbucketLinkOrgSlug && !isInvalidBitbucketLink) {
      // oxlint-disable-next-line react/set-state-in-effect
      selectOrganization(bitbucketLinkOrgSlug);
    }
  }, [bitbucketLinkOrgSlug, isInvalidBitbucketLink, selectOrganization]);

  const hasAccess = organization?.access.includes('org:integrations');

  // Make the link's organization the active one, so the pipeline modal runs in
  // it. Without org subdomains the active organization is otherwise the one the
  // user last visited. Only once the user is known to be able to install there:
  // the slug in the link isn't signed.
  useEffect(() => {
    if (
      isBitbucketLink &&
      organization?.slug === selectedOrgSlug &&
      hasAccess &&
      activeOrganization?.slug !== organization.slug
    ) {
      ConfigStore.set('lastOrganization', organization.slug);
    }
  }, [
    isBitbucketLink,
    organization,
    selectedOrgSlug,
    hasAccess,
    activeOrganization?.slug,
  ]);

  const {startFlow} = useAddIntegration();

  // Lands the user on the integration's settings page after a successful
  // API-driven install. Used as `startFlow`'s `onInstall` callback by both
  // the GitHub App listing and Discord App Directory entry points.
  const onInstall = useCallback(
    (data: Integration) => {
      const orgId = organization?.slug;
      const normalizedUrl = normalizeUrl(
        `/settings/${orgId}/integrations/${data.provider.key}/${data.id}/`
      );
      // Preserve the `next` param (e.g. Vercel's marketplace return URL) so the
      // integration's configure page can offer a "Complete on <provider>" link
      // back to where the install was initiated.
      const search = qs.stringifySearch({next: nextParam || undefined});
      testableWindowLocation.assign(
        `${organization?.links.organizationUrl || ''}${normalizedUrl}${search}`
      );
    },
    [organization, nextParam]
  );

  // GitHub App listing installs arrive here with `installationId` as a URL
  // path segment. The install button uses this as `initialData` for the
  // pipeline modal.
  const gitHubAppListingParams = useMemo<Record<string, string> | null>(() => {
    if (integrationSlug !== 'github' || !installationId) {
      return null;
    }
    return {installation_id: installationId};
  }, [integrationSlug, installationId]);

  // Origin marketplace installs arrive here with the signed installation receipt
  // in the URL query (forwarded from `/extensions/cursor_origin/setup/`). The
  // pipeline verifies it again before it trusts the installation it names.
  const cursorOriginParams = useMemo<Record<string, string> | null>(() => {
    if (integrationSlug !== 'cursor_origin') {
      return null;
    }
    if (installationReceipt === null) {
      return null;
    }
    return {installationReceipt};
  }, [integrationSlug, installationReceipt]);

  // Discord App Directory installs arrive here with `code` and `guild_id` in
  // the URL query (forwarded from `/extensions/discord/configure/`). The
  // install button uses these as `initialData` for the pipeline modal.
  const discordAppDirectoryParams = useMemo<Record<string, string> | null>(() => {
    if (integrationSlug !== 'discord') {
      return null;
    }
    if (code === null || guildId === null) {
      return null;
    }
    return {code, guild_id: guildId, use_configure: '1'};
  }, [integrationSlug, code, guildId]);

  // Microsoft Teams, Jira Cloud and Bitbucket Forge installs arrive here with
  // `signed_params` in the URL query, linked or forwarded from the provider
  // (e.g. `/extensions/jira/configure/`, or the Sentry page in a Bitbucket
  // workspace's settings). The install button uses it as `initialData` for the
  // pipeline modal.
  const signedInstallParams = useMemo<Record<string, string> | null>(() => {
    if (!SIGNED_PARAMS_PROVIDERS.has(integrationSlug)) {
      return null;
    }
    if (signedParams === null) {
      return null;
    }
    return {signedParams};
  }, [integrationSlug, signedParams]);

  // Vercel marketplace installs arrive here (forwarded from
  // `/extensions/vercel/configure/`) with the OAuth `code` Vercel already
  // granted. The install pipeline exchanges that code, so we forward it as
  // initialData for the modal -- no second authorize round-trip.
  const vercelParams = useMemo<Record<string, string> | null>(() => {
    if (integrationSlug !== 'vercel') {
      return null;
    }
    if (code === null) {
      return null;
    }
    return {code};
  }, [integrationSlug, code]);

  // Azure DevOps Marketplace installs arrive here with `targetId` in the URL
  // query (forwarded from `/extensions/vsts/configure/`). It identifies the
  // Azure DevOps organization to install; the `vsts` pipeline treats it as a
  // pre-selected account (verified against the user's memberships) and
  // auto-advances past account selection.
  const vstsParams = useMemo<Record<string, string> | null>(() => {
    if (integrationSlug !== 'vsts') {
      return null;
    }
    if (targetId === null) {
      return null;
    }
    return {targetId};
  }, [integrationSlug, targetId]);

  // A flow is invalid when the resolved provider has no pipeline registered for
  // it. Every first-party provider should have one, so this only happens for an
  // unsupported provider landing on this page -- we surface it instead of
  // rendering a dead install button.
  const isInvalidFlow = useMemo(() => {
    if (!provider) {
      return false;
    }
    try {
      // `provider.key` is an unconstrained string; an unsupported provider has
      // no registered pipeline and `getPipelineDefinition` throws for it.
      getPipelineDefinition(
        'integration',
        provider.key as ProvidersByType['integration']
      );
      return false;
    } catch {
      return true;
    }
  }, [provider]);

  useEffect(() => {
    if (provider && isInvalidFlow) {
      Sentry.captureException(
        new Error(`No integration pipeline registered for ${provider.key}`)
      );
    }
  }, [provider, isInvalidFlow]);

  const handleInstallClick = useCallback(() => {
    if (!provider || !organization || isInvalidFlow) {
      return;
    }

    // Each provider-initiated entry point contributes its own params bag.
    // Whichever one is non-null is forwarded to the API pipeline modal as
    // initial data; otherwise the flow starts with no provider-supplied params.
    const urlParams =
      gitHubAppListingParams ??
      cursorOriginParams ??
      discordAppDirectoryParams ??
      signedInstallParams ??
      vercelParams ??
      vstsParams ??
      undefined;

    startFlow({provider, organization, onInstall, urlParams});
  }, [
    provider,
    organization,
    isInvalidFlow,
    gitHubAppListingParams,
    cursorOriginParams,
    discordAppDirectoryParams,
    signedInstallParams,
    vercelParams,
    vstsParams,
    startFlow,
    onInstall,
  ]);

  // A Bitbucket link already names the workspace and the organization, so it
  // goes straight to the pipeline's confirm step once that organization is
  // active, unless the install button is disabled. The button stays on the page
  // to reopen it.
  const shouldAutoStart =
    isBitbucketLink &&
    !isInvalidBitbucketLink &&
    !!hasAccess &&
    !isInvalidFlow &&
    !!organization &&
    activeOrganization?.slug === organization.slug;
  const autoStartedRef = useRef(false);
  const autoStart = useCallback(() => {
    if (autoStartedRef.current) {
      return;
    }
    autoStartedRef.current = true;
    handleInstallClick();
  }, [handleInstallClick]);

  const renderAddButton = useMemo(() => {
    if (!provider || !organization) {
      return null;
    }

    if (isInvalidFlow) {
      return (
        <Alert.Container>
          <Alert variant="danger">
            {tct('Sentry does not support installing [provider] from this page.', {
              provider: <strong>{provider.name}</strong>,
            })}
          </Alert>
        </Alert.Container>
      );
    }

    const {features} = provider.metadata;

    // Prepare the features list
    const featuresComponents = features.map(f => ({
      featureGate: f.featureGate,
      description: (
        <Text density="comfortable">
          <span dangerouslySetInnerHTML={{__html: singleLineRenderer(f.description)}} />
        </Text>
      ),
    }));

    const {IntegrationFeatures} = getIntegrationFeatureGate();

    return (
      <IntegrationFeatures organization={organization} features={featuresComponents}>
        {({disabled, disabledReason}) => (
          <Stack align="center" justify="center">
            <Button
              variant="primary"
              disabled={!hasAccess || disabled}
              onClick={handleInstallClick}
            >
              {t('Install %s', provider.name)}
            </Button>
            {disabled && <IntegrationLayout.DisabledNotice reason={disabledReason} />}
            {shouldAutoStart && !disabled && <StartOnMount onStart={autoStart} />}
          </Stack>
        )}
      </IntegrationFeatures>
    );
  }, [
    provider,
    organization,
    hasAccess,
    handleInstallClick,
    isInvalidFlow,
    shouldAutoStart,
    autoStart,
  ]);

  const renderBottom = useMemo(() => {
    const {FeatureList} = getIntegrationFeatureGate();

    if (isPendingSelection) {
      return <LoadingIndicator />;
    }

    return (
      <Fragment>
        {selectedOrgSlug && organization && !hasAccess && (
          <Alert.Container>
            <Alert variant="danger">
              <p>
                {tct(
                  `You do not have permission to install integrations in
                [organization]. Ask an organization owner or manager to
                visit this page to finish installing this integration.`,
                  {organization: <strong>{organization.slug}</strong>}
                )}
              </p>
              <TextCopyInput>{generateOrgSlugUrl(selectedOrgSlug)}</TextCopyInput>
            </Alert>
          </Alert.Container>
        )}

        {provider && organization && hasAccess && FeatureList && (
          <Fragment>
            <p>
              {tct(
                'The following features will be available for [organization] when installed.',
                {organization: <strong>{organization.slug}</strong>}
              )}
            </p>
            <FeatureList
              organization={organization}
              features={provider.metadata.features}
              provider={provider}
            />
          </Fragment>
        )}
        <div className="form-actions">{renderAddButton}</div>
      </Fragment>
    );
  }, [
    isPendingSelection,
    hasAccess,
    provider,
    organization,
    renderAddButton,
    selectedOrgSlug,
  ]);

  if (isPendingOrganizations) {
    return <LoadingIndicator />;
  }

  if (organizationsError) {
    return <RouteError error={organizationsError} />;
  }

  const options = organizations.map((org: Organization) => ({
    value: org.slug,
    label: (
      <IdBadge
        organization={org}
        avatarSize={20}
        displayName={org.name}
        avatarProps={{consistentWidth: true}}
      />
    ),
  }));

  if (isBitbucketLink) {
    return (
      <NarrowLayout>
        <SentryDocumentTitle title={t('Finish integration installation')} />
        <Heading as="h3" size="xl">
          {t('Finish integration installation')}
        </Heading>
        {isInvalidBitbucketLink ? (
          <Alert.Container>
            <Alert variant="danger">
              {t(
                "This link is incomplete. Get a new link from the Sentry page in your Bitbucket workspace's settings."
              )}
            </Alert>
          </Alert.Container>
        ) : organizationQuery.error ? (
          <Alert.Container>
            <Alert variant="danger">
              {tct(
                "Can't connect Bitbucket to [organization]: it doesn't exist, or you're not a member of it.",
                {organization: <strong>{bitbucketLinkOrgSlug}</strong>}
              )}
            </Alert>
          </Alert.Container>
        ) : (
          renderBottom
        )}
      </NarrowLayout>
    );
  }

  return (
    <NarrowLayout>
      <SentryDocumentTitle title={t('Choose Installation Organization')} />
      <h3>{t('Finish integration installation')}</h3>
      {integrationSlug === 'github' && installationId && (
        <GitHubInstallationCallout installationId={installationId} />
      )}
      <p>
        {tct(
          `Please pick a specific [organization:organization] to link with
          your integration installation of [integation].`,
          {organization: <strong />, integation: <strong>{integrationSlug}</strong>}
        )}
      </p>
      <FieldGroup label={t('Organization')} inline={false} stacked required>
        <Select
          onChange={(option: SelectOption<string>) => selectOrganization(option.value)}
          value={selectedOrgSlug}
          placeholder={t('Select an organization')}
          options={options}
        />
      </FieldGroup>
      {renderBottom}
    </NarrowLayout>
  );
}

/**
 * Calls `onStart` when it mounts, so a flow starts only where it's rendered.
 */
function StartOnMount({onStart}: {onStart: () => void}) {
  useEffect(() => {
    onStart();
  }, [onStart]);
  return null;
}
