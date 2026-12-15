import {IconOpen} from '@sentry/icons/open';

import {Flex} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';
import {Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';
import {useStatusPageList} from 'sentry/views/insights/http/queries/useStatusPageList';

interface Props {
  domain?: string;
}

export function DomainStatusLink({domain}: Props) {
  const statusPageList = useStatusPageList();

  if (!domain) {
    return null;
  }

  const statusPageURL = statusPageList?.domainToStatusPageUrls?.[domain];

  if (!statusPageURL) {
    return null;
  }

  return (
    <Flex display="inline-flex" align="center" gap="md">
      {props => (
        <ExternalLink {...props} href={statusPageURL}>
          <Text size="md" bold={false} variant="inherit">
            {t('Status')}
          </Text>
          <IconOpen />
        </ExternalLink>
      )}
    </Flex>
  );
}
