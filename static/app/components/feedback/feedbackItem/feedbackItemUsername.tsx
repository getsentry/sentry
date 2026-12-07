import {type CSSProperties, Fragment, useId} from 'react';
import {IconMail} from '@sentry/icons/mail';

import {LinkButton} from '@sentry/scraps/button';
import {InfoText} from '@sentry/scraps/info';
import {Flex} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';
import {Tooltip} from '@sentry/scraps/tooltip';

import {useOrganizationSeerSetup} from 'sentry/components/events/autofix/useOrganizationSeerSetup';
import {t} from 'sentry/locale';
import type {FeedbackIssue} from 'sentry/utils/feedback/types';
import {selectText} from 'sentry/utils/selectText';
import {useCopyToClipboard} from 'sentry/utils/useCopyToClipboard';
import {useOrganization} from 'sentry/utils/useOrganization';

interface Props {
  feedbackIssue: FeedbackIssue;
  className?: string;
  style?: CSSProperties;
}

export function FeedbackItemUsername({className, feedbackIssue, style}: Props) {
  const name = feedbackIssue.metadata.name;
  const email = feedbackIssue.metadata.contact_email;

  const organization = useOrganization();
  const {areAiFeaturesAllowed} = useOrganizationSeerSetup();
  const nameOrEmail = name || email;
  const isSameNameAndEmail = name === email;

  const user = name && email && !isSameNameAndEmail ? `${name} <${email}>` : nameOrEmail;
  const hasSeparateEmail = name && email && !isSameNameAndEmail;

  const summary = feedbackIssue.metadata.summary;

  const userNodeId = useId();

  const {copy} = useCopyToClipboard();

  function copyReporter() {
    const node = document.getElementById(userNodeId);
    if (node) {
      selectText(node);
    }
    copy(user ?? '');
  }

  if (!name && !email) {
    return (
      <Text size="sm" bold>
        {t('Anonymous User')}
      </Text>
    );
  }

  const emailSubject =
    areAiFeaturesAllowed && summary
      ? `Following up from ${organization.name}: ${summary}`
      : `Following up from ${organization.name}`;

  const mailToHref = `mailto:${email}?subject=${encodeURIComponent(emailSubject)}&body=${encodeURIComponent(
    feedbackIssue.metadata.message
      .split('\n')
      .map(s => `> ${s}`)
      .join('\n')
  )}`;

  const emailButton = email ? (
    <Tooltip title={t('Email %s', user)} skipWrapper>
      <LinkButton
        href={mailToHref}
        external
        icon={<IconMail variant="muted" />}
        aria-label={t('Email %s', user)}
        variant="transparent"
        size="zero"
      />
    </Tooltip>
  ) : null;
  const copyTitle = t('Click to copy %s', user);

  return (
    <Flex
      id={userNodeId}
      align="center"
      wrap="wrap"
      gap={hasSeparateEmail ? 'sm' : '2xs'}
      minWidth={0}
      className={className}
      style={style}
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
