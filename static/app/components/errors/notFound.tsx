import {Fragment, useMemo} from 'react';
import {useStore} from 'zustand';

import notFoundIllustration from 'sentry-images/404.svg';

import {Button, LinkButton} from '@sentry/scraps/button';
import {EmptyState} from '@sentry/scraps/emptyState';
import {Image} from '@sentry/scraps/image';
import type {LinkProps} from '@sentry/scraps/link';

import {t} from 'sentry/locale';
import {useRouteConfig} from 'sentry/router/routeConfigContext';
import {suggestRoute} from 'sentry/router/suggestRoute';
import {ConfigStore} from 'sentry/stores/configStore';
import {ProjectsStore} from 'sentry/stores/projectsStore';
import {trackAnalytics} from 'sentry/utils/analytics';
import {showIntercom} from 'sentry/utils/intercom';
import {useLocation} from 'sentry/utils/useLocation';
import {useOrganization} from 'sentry/utils/useOrganization';

interface NotFoundProps {
  /**
   * Where the missing thing would have been listed. Defaults to the closest page to
   * the current URL, then to the issue feed.
   */
  returnTo?: {label: string; to: LinkProps['to']};
}

export function NotFound({returnTo}: NotFoundProps) {
  return (
    <EmptyState
      padding="xl"
      justify="center"
      illustration={
        <picture>
          {/* Browsers don't pass prefers-reduced-motion into <img> SVGs, so select the still frame here. */}
          <source
            media="(prefers-reduced-motion: reduce)"
            srcSet={`${notFoundIllustration}#still`}
          />
          <Image
            src={notFoundIllustration}
            alt=""
            width="360px"
            aspectRatio="574 / 316"
          />
        </picture>
      }
      title={t('404 — Page not found.')}
      description={t('We looked, and then we gave up.')}
      action={
        <Fragment>
          <ReturnButton returnTo={returnTo} />
          <ContactButton />
        </Fragment>
      }
    />
  );
}

function ReturnButton({returnTo}: NotFoundProps) {
  const organization = useOrganization({allowNull: true});
  const suggestion = useSuggestedRoute();

  if (returnTo) {
    return (
      <LinkButton variant="primary" to={returnTo.to}>
        {returnTo.label}
      </LinkButton>
    );
  }

  if (suggestion) {
    // `to` would rewrite customer domain paths such as `/settings/members/`.
    return (
      <LinkButton variant="primary" href={suggestion.path}>
        {t('Go to %s', suggestion.label)}
      </LinkButton>
    );
  }

  if (organization) {
    return (
      <LinkButton variant="primary" to={`/organizations/${organization.slug}/issues/`}>
        {t('Go to issues')}
      </LinkButton>
    );
  }

  // Without an organization, let the server decide between login and the last used org.
  return (
    <LinkButton variant="primary" href="/">
      {t('Go to Sentry')}
    </LinkButton>
  );
}

function useSuggestedRoute() {
  const {pathname} = useLocation();
  const routeConfig = useRouteConfig();
  const orgSlug = useOrganization({allowNull: true})?.slug;
  const projects = useStore(ProjectsStore, state => state.projects);

  return useMemo(
    () =>
      routeConfig &&
      suggestRoute(routeConfig, pathname, {
        orgSlug,
        projectSlugs: new Set(projects.map(({slug}) => slug)),
      }),
    [routeConfig, pathname, orgSlug, projects]
  );
}

function ContactButton() {
  const organization = useOrganization({allowNull: true});
  const supportEmail = useStore(ConfigStore, state => state.supportEmail);
  const intercomAppId = useStore(ConfigStore, state => state.intercomAppId);

  if (!supportEmail) {
    return (
      <LinkButton external href="https://github.com/getsentry/sentry/issues/new/choose">
        {t('Contact us')}
      </LinkButton>
    );
  }

  if (!organization || !intercomAppId) {
    return <LinkButton href={`mailto:${supportEmail}`}>{t('Contact us')}</LinkButton>;
  }

  return (
    <Button
      onClick={async () => {
        trackAnalytics('intercom_link.clicked', {organization, source: 'not-found'});
        try {
          await showIntercom(organization.slug);
        } catch {
          window.location.href = `mailto:${supportEmail}`;
        }
      }}
    >
      {t('Contact us')}
    </Button>
  );
}
