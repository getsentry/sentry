import styled from '@emotion/styled';

import {Link} from '@sentry/scraps/link';

import {useLocation} from 'sentry/utils/useLocation';
import {makeDistributionsDrawerLocation} from 'sentry/views/issueDetails/groupDistributions/distributionsDrawerQuery';
import {DrawerTab} from 'sentry/views/issueDetails/groupDistributions/types';
import type {GroupTag} from 'sentry/views/issueDetails/groupTags/useGroupTags';

interface Props {
  children: React.ReactNode;
  flag: GroupTag;
}

export function FlagDetailsLink({flag, children}: Props) {
  const location = useLocation();

  return (
    <StyledLink
      to={makeDistributionsDrawerLocation({
        location,
        query: {tab: DrawerTab.FEATURE_FLAGS},
        tagKey: flag.key,
      })}
    >
      {children}
    </StyledLink>
  );
}

const StyledLink = styled(Link)`
  border-radius: ${p => p.theme.radius.md};

  display: block;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  width: auto;

  &:hover [data-underline-on-hover='true'] {
    text-decoration: underline;
  }
`;
