import {IconMail} from '@sentry/icons/mail';

import {LinkButton} from '@sentry/scraps/button';
import {CopyToClipboardButton} from '@sentry/scraps/clipboard';
import {InfoText} from '@sentry/scraps/info';
import {Flex} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {useOrganizationSeerSetup} from 'sentry/components/events/autofix/useOrganizationSeerSetup';
import {t} from 'sentry/locale';
import type {FeedbackIssue} from 'sentry/utils/feedback/types';
import {useOrganization} from 'sentry/utils/useOrganization';

interface Props {
  feedbackIssue: FeedbackIssue;
}

export function FeedbackItemUsername({feedbackIssue}: Props) {
  const {name, contact_email: email, summary, message} = feedbackIssue.metadata;
  const organization = useOrganization();
  const {areAiFeaturesAllowed} = useOrganizationSeerSetup();
  const nameOrEmail = name || email;

  if (!nameOrEmail) {
    return (
      <Text size="sm" bold>
        {t('Anonymous User')}
      </Text>
    );
  }

  const hasSeparateEmail = name && email && name !== email;
  const user = hasSeparateEmail ? `${name} <${email}>` : nameOrEmail;

  const emailSubject =
    areAiFeaturesAllowed && summary
      ? `Following up from ${organization.name}: ${summary}`
      : `Following up from ${organization.name}`;

  const mailToHref = `mailto:${email}?subject=${encodeURIComponent(emailSubject)}&body=${encodeURIComponent(
    message
      .split('\n')
      .map(s => `> ${s}`)
      .join('\n')
  )}`;

  const actions = (
    <Flex align="center" gap="2xs" flexShrink={0}>
      <CopyToClipboardButton
        aria-label={t('Copy reporter details')}
        tooltipProps={{title: t('Copy reporter details')}}
        size="zero"
        variant="transparent"
        text={user}
      />
      {email && (
        <LinkButton
          href={mailToHref}
          external
          icon={<IconMail variant="muted" />}
          tooltipProps={{title: t('Email %s', user)}}
          aria-label={t('Email %s', user)}
          variant="transparent"
          size="zero"
        />
      )}
    </Flex>
  );

  return (
    <Flex align="center" wrap="wrap" gap="sm" minWidth={0}>
      <Flex align="center" gap="2xs" minWidth={0} maxWidth="100%">
        <InfoText size="sm" bold mode="overflowOnly" title={nameOrEmail}>
          {nameOrEmail}
        </InfoText>
        {!hasSeparateEmail && actions}
      </Flex>
      {hasSeparateEmail && (
        <Flex align="center" gap="2xs" minWidth={0} maxWidth="100%">
          <InfoText size="sm" variant="muted" mode="overflowOnly" title={email}>
            {email}
          </InfoText>
          {actions}
        </Flex>
      )}
    </Flex>
  );
}
