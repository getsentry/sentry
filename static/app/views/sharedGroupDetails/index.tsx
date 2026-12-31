import {useMemo} from 'react';
import styled from '@emotion/styled';
import {useQuery} from '@tanstack/react-query';

import sentryPattern from 'sentry-images/pattern/sentry-pattern.png';

import {Container, Flex, Surface} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {Text} from '@sentry/scraps/text';

import {NotFound} from 'sentry/components/errors/notFound';
import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {LogoSentry} from 'sentry/components/logoSentry';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {t} from 'sentry/locale';
import type {Group} from 'sentry/types/group';
import type {Organization, SharedViewOrganization} from 'sentry/types/organization';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {OrganizationContext} from 'sentry/utils/organizationContext';
import {isNotFoundError} from 'sentry/utils/requestError/requestError';
import {useParams} from 'sentry/utils/useParams';

import {SharedEventContent} from './sharedEventContent';
import {SharedGroupHeader} from './sharedGroupHeader';

// TODO(shared-issues): Give this endpoint its own response type instead of
// treating the shared issue payload as a full Group.
type SharedGroupDetailsResponse = Group & {
  project: Group['project'] & {organization: SharedViewOrganization};
};

export default function SharedGroupDetails() {
  const {shareId, orgId} = useParams<{orgId: string | undefined; shareId: string}>();

  const orgSlug = useMemo(() => {
    if (orgId) {
      return orgId;
    }
    const {customerDomain} = window.__initialData || {};
    if (customerDomain?.subdomain) {
      return customerDomain.subdomain;
    }
    return null;
  }, [orgId]);

  const {
    data: group,
    isLoading,
    isError,
    error,
    refetch,
  } = useQuery({
    ...apiOptions.as<SharedGroupDetailsResponse>()(
      '/organizations/$organizationIdOrSlug/shared/issues/$shareId/',
      {path: {organizationIdOrSlug: orgSlug!, shareId}, staleTime: 0}
    ),
    enabled: !!orgSlug,
  });

  if (isLoading) {
    return <LoadingIndicator />;
  }

  if (isNotFoundError(error)) {
    return <NotFound />;
  }

  if (isError) {
    return <LoadingError onRetry={refetch} />;
  }

  if (!group || !orgSlug) {
    return <NotFound />;
  }

  const org: SharedViewOrganization = {...group.project.organization, features: []};

  return (
    <SentryDocumentTitle noSuffix title={group?.title ?? 'Sentry'}>
      <OrganizationContext value={org as Organization}>
        <PatternBackground />
        <Container padding="3xl 0" edgeGutter="0">
          <Surface variant="overlay" elevation="medium" maxWidth="960px" margin="0 auto">
            <Flex
              align="center"
              justify="between"
              padding="xl 3xl"
              background="secondary"
              borderBottomColor="primary"
              radius="md md 0 0"
            >
              <Link to="/" aria-label={t('Sentry')}>
                <HeaderLogo height="20px" />
              </Link>
              {group.permalink && (
                <Link to={group.permalink}>
                  <Text variant="primary">{t('Details')}</Text>
                </Link>
              )}
            </Flex>
            <SharedGroupHeader group={group} />
            <Container padding="3xl">
              <SharedEventContent
                organization={org}
                group={group}
                event={group.latestEvent}
                project={group.project}
              />
            </Container>
          </Surface>
        </Container>
      </OrganizationContext>
    </SentryDocumentTitle>
  );
}

const HeaderLogo = styled(LogoSentry)`
  display: block;
  color: ${p => p.theme.tokens.content.primary};
`;

const PatternBackground = styled('div')`
  position: fixed;
  inset: 0;
  z-index: -1;
  background: #f2f1f3 url(${sentryPattern});
  background-size: 340px;
  opacity: ${p => (p.theme.type === 'dark' ? 1 : 0.4)};
  filter: ${p => (p.theme.type === 'dark' ? 'invert(1) brightness(0.6)' : 'none')};
`;
