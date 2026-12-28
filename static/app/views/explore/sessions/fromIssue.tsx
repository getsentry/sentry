import {IconArrow} from '@sentry/icons/arrow';
import {IconClose} from '@sentry/icons/close';
import {parseAsString, useQueryState} from 'nuqs';

import {Button, LinkButton} from '@sentry/scraps/button';
import {Container, Flex} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useGroup} from 'sentry/views/issueDetails/useGroup';

import {getIssuePathname} from './urls';

/**
 * The issue a Sessions or Users page was opened from (`?issue=<id>`): what it
 * is, and the way back to it. The page's filters are the issue's cohort, so
 * the strip only names it and links back; dismissing it keeps the filters.
 */
export function FromIssueBanner() {
  const organization = useOrganization();
  const [issueId, setIssueId] = useQueryState('issue', parseAsString);
  const {data: group} = useGroup({groupId: issueId ?? '', options: {enabled: !!issueId}});
  if (!issueId) {
    return null;
  }
  return (
    <Container
      padding="sm md"
      radius="md"
      borderColor="primary"
      background="secondary"
      data-test-id="from-issue"
    >
      <Flex gap="md" align="center">
        <LinkButton
          size="xs"
          icon={<IconArrow direction="left" />}
          to={getIssuePathname(organization.slug, Number(issueId))}
        >
          {group?.shortId ?? t('Back to issue')}
        </LinkButton>
        <Flex flex={1} minWidth="0">
          <Text size="sm" ellipsis>
            {group
              ? t('Filtered to the sessions of %s', group.title)
              : t('Filtered to the sessions of an issue')}
          </Text>
        </Flex>
        <Button
          size="xs"
          variant="transparent"
          icon={<IconClose />}
          aria-label={t('Dismiss')}
          onClick={() => setIssueId(null)}
        />
      </Flex>
    </Container>
  );
}
