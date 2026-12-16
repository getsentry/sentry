import styled from '@emotion/styled';

import {Flex, type FlexProps} from '@sentry/scraps/layout';
import {Table} from '@sentry/scraps/table';

import {IdBadge} from 'sentry/components/idBadge';

export const TeamInsightsTable = styled(Table)`
  font-size: ${p => p.theme.font.size.md};
  white-space: nowrap;
  margin-bottom: 0;
  border: 0;
  box-shadow: unset;

  [role='cell'] {
    padding: ${p => p.theme.space.md} ${p => p.theme.space.xl};
  }
`;

export function ProjectBadgeContainer(props: FlexProps) {
  return <Flex align="center" {...props} />;
}

export const ProjectBadge = styled(IdBadge)`
  flex-shrink: 0;
`;
