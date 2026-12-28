import {Fragment} from 'react';
import {useStore} from 'zustand';

import notFoundIllustration from 'sentry-images/404.svg';

import {Button, LinkButton} from '@sentry/scraps/button';
import {EmptyState} from '@sentry/scraps/emptyState';
import {Image} from '@sentry/scraps/image';
import type {LinkProps} from '@sentry/scraps/link';

import {t} from 'sentry/locale';
import {ConfigStore} from 'sentry/stores/configStore';
import {trackAnalytics} from 'sentry/utils/analytics';
import {showIntercom} from 'sentry/utils/intercom';
import {useOrganization} from 'sentry/utils/useOrganization';

interface NotFoundProps {
  /**
   * Where the missing thing would have been listed. Defaults to the issue feed.
   */
  returnTo?: {label: string; to: LinkProps['to']};
}

export function NotFound({returnTo}: NotFoundProps) {
  return (
    <EmptyState
      padding="xl"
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

  if (returnTo) {
    return (
      <LinkButton variant="primary" to={returnTo.to}>
        {returnTo.label}
      </LinkButton>
    );
  }

  if (organization) {
    return (
      <LinkButton variant="primary" to={`/organizations/${organization.slug}/issues/`}>
        {t('Return to issues')}
      </LinkButton>
    );
  }

  // Without an organization, let the server decide between login and the last used org.
  return (
    <LinkButton variant="primary" href="/">
      {t('Return to Sentry')}
    </LinkButton>
  );
}

function ContactButton() {
  const organization = useOrganization({allowNull: true});
  const supportEmail = useStore(ConfigStore, state => state.supportEmail);
  const intercomAppId = useStore(ConfigStore, state => state.intercomAppId);

  if (!supportEmail) {
    return (
      <LinkButton external href="https://github.com/getsentry/sentry/issues/new/choose">
        {t('Open a GitHub issue')}
      </LinkButton>
    );
  }

  if (!organization || !intercomAppId) {
    return <LinkButton href={`mailto:${supportEmail}`}>{t('Email support')}</LinkButton>;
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
      {t('Chat with support')}
    </Button>
  );
}
