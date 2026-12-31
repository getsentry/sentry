import {Alert} from '@sentry/scraps/alert';
import {Container, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {t, tct} from 'sentry/locale';

import {ConnectionSummary} from './connectionSummary';
import type {InstallSessionConfirm} from './types';

export function ConfirmStep({page}: {page: InstallSessionConfirm}) {
  const {connectedOrganizations, githubAccount, organization} = page;

  return (
    <Stack gap="xl">
      <ConnectionSummary githubAccount={githubAccount} organization={organization} />
      {connectedOrganizations.length > 0 && (
        <Alert variant="warning">
          <Stack gap="sm">
            <Text as="p">
              {connectedOrganizations.length === 1
                ? tct(
                    'The GitHub account [account] is already connected to your Sentry organization:',
                    {account: <strong>{githubAccount}</strong>}
                  )
                : tct(
                    'The GitHub account [account] is already connected to your Sentry organizations:',
                    {account: <strong>{githubAccount}</strong>}
                  )}
            </Text>
            {connectedOrganizations.map(({name, slug}) => (
              <Text as="p" key={slug} bold wordBreak="break-word">
                {`${name} (${slug})`}
              </Text>
            ))}
            <Text as="p">
              {tct(
                'This adds it to a different organization, [name] ([slug]). Only continue if you meant to connect it there too.',
                {name: <strong>{organization.name}</strong>, slug: organization.slug}
              )}
            </Text>
          </Stack>
        </Alert>
      )}
      <Stack gap="sm" align="center">
        <Text as="p" align="center">
          {t('Check that this code matches the one you were shown.')}
        </Text>
        <Container background="secondary" radius="md" padding="md xl">
          <Text size="xl" bold monospace wrap="nowrap">
            {page.userCode}
          </Text>
        </Container>
      </Stack>
      <Text as="p" size="sm" variant="muted" wordBreak="break-word">
        {getStartedBy(page)}{' '}
        {t("A tool or an AI agent can start this with someone's account.")}
      </Text>
      <Text as="p" size="sm" variant="muted">
        {t(
          'This gives the Sentry organization access to the repositories that the Sentry app can see on this GitHub account. Only continue if you started this, or know who did.'
        )}
      </Text>
      <Text as="p" size="sm" variant="muted">
        {t(
          "You'll be sent to GitHub to sign in. If the app is already installed on this account, it's connected right away. Otherwise you'll install it first."
        )}
      </Text>
    </Stack>
  );
}

function getStartedBy({createdByAgent, creator}: InstallSessionConfirm) {
  if (!creator) {
    return createdByAgent
      ? t('Started by Seer with the account of an unknown user.')
      : t('Started with the account of an unknown user.');
  }
  const {email, name} = creator;
  if (!email) {
    return createdByAgent
      ? t(
          "Started by Seer with the account of %s, whose email address isn't verified.",
          name
        )
      : t("Started with the account of %s, whose email address isn't verified.", name);
  }
  return createdByAgent
    ? t('Started by Seer with the account of %s (%s).', name, email)
    : t('Started with the account of %s (%s).', name, email);
}
