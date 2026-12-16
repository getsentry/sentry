import {Fragment, useRef} from 'react';
import {IconMail} from '@sentry/icons/mail';

import {LinkButton} from '@sentry/scraps/button';
import {InfoText} from '@sentry/scraps/info';
import {Flex} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {useOrganizationSeerSetup} from 'sentry/components/events/autofix/useOrganizationSeerSetup';
import {t} from 'sentry/locale';
import type {FeedbackIssue} from 'sentry/utils/feedback/types';
import {selectText} from 'sentry/utils/selectText';
import {useCopyToClipboard} from 'sentry/utils/useCopyToClipboard';
import {useOrganization} from 'sentry/utils/useOrganization';

interface Props {
  feedbackIssue: FeedbackIssue;
}

export function FeedbackItemUsername({feedbackIssue}: Props) {
  const {name, contact_email: email, summary, message} = feedbackIssue.metadata;
  const organization = useOrganization();
  const {areAiFeaturesAllowed} = useOrganizationSeerSetup();
  const {copy} = useCopyToClipboard();
  const reporterRef = useRef<HTMLDivElement>(null);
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

  function copyReporter() {
    if (reporterRef.current) {
      selectText(reporterRef.current);
    }
    copy(user);
  }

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

  const emailButton = email ? (
    <LinkButton
      href={mailToHref}
      external
      icon={<IconMail variant="muted" />}
      tooltipProps={{title: t('Email %s', user)}}
      aria-label={t('Email %s', user)}
      variant="transparent"
      size="zero"
    />
  ) : null;
  const copyTitle = t('Click to copy %s', user);

  return (
    <Flex
      ref={reporterRef}
      align="center"
      wrap="wrap"
      gap={hasSeparateEmail ? 'sm' : '2xs'}
      minWidth={0}
    >
      <Flex align="center" gap="2xs" minWidth={0} maxWidth="100%">
        <InfoText
          size="sm"
          bold
          mode="overflowOnly"
          title={copyTitle}
          onClick={copyReporter}
        >
          {nameOrEmail}
        </InfoText>
        {!hasSeparateEmail && emailButton}
      </Flex>
      {hasSeparateEmail && (
        <Fragment>
          {' '}
          <Flex align="center" gap="2xs" minWidth={0} maxWidth="100%">
            <InfoText
              size="sm"
              variant="muted"
              mode="overflowOnly"
              title={copyTitle}
              onClick={copyReporter}
            >
              {email}
            </InfoText>
            {emailButton}
          </Flex>
        </Fragment>
      )}
    </Flex>
  );
}
