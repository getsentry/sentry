import {Fragment} from 'react';
import {IconMegaphone} from '@sentry/icons/megaphone';

import {LinkButton} from '@sentry/scraps/button';
import {Text} from '@sentry/scraps/text';

import {t, tn} from 'sentry/locale';
import type {Group} from 'sentry/types/group';
import type {Project} from 'sentry/types/project';
import {getConfigForIssueType} from 'sentry/utils/issueTypeConfig';
import {Divider} from 'sentry/views/issueDetails/divider';
import {Tab, TabPaths} from 'sentry/views/issueDetails/types';
import {useGroupDetailsRoute} from 'sentry/views/issueDetails/useGroupDetailsRoute';

export function UserFeedbackBadge({group, project}: {group: Group; project: Project}) {
  const {baseUrl} = useGroupDetailsRoute();

  const issueTypeConfig = getConfigForIssueType(group, project);

  if (!issueTypeConfig.pages.userFeedback.enabled || group.userReportCount <= 0) {
    return null;
  }

  return (
    <Fragment>
      <Divider />
      <LinkButton
        type="button"
        variant="link"
        icon={<IconMegaphone size="xs" variant="muted" />}
        to={{pathname: `${baseUrl}${TabPaths[Tab.USER_FEEDBACK]}`}}
        replace
        aria-label={t("View this issue's feedback")}
      >
        <Text variant="muted" underline="dotted">
          {tn('%s User Report', '%s User Reports', group.userReportCount)}
        </Text>
      </LinkButton>
    </Fragment>
  );
}
