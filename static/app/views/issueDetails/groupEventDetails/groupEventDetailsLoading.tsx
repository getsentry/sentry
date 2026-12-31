import type {ReactNode} from 'react';
import styled from '@emotion/styled';

import {Flex} from '@sentry/scraps/layout';

import {Placeholder} from 'sentry/components/placeholder';

/**
 * Do not import more things into this component since it is used in routes.ts
 */
export function GroupEventDetailsLoading() {
  return (
    <div>
      <LoadingGroupContent>
        <LoadingHeader>
          <Flex align="center" gap="md">
            <Placeholder width="100px" height="22px" />
            <Placeholder width="100px" height="22px" />
          </Flex>
          <Flex align="center" gap="md">
            <Placeholder width="80px" height="22px" />
            <Placeholder width="80px" height="22px" />
            <Placeholder width="80px" height="22px" />
            <Placeholder width="80px" height="22px" />
            <Placeholder width="80px" height="22px" />
          </Flex>
        </LoadingHeader>
        <LoadingHeader>
          <Placeholder width="100%" height="22px" />
        </LoadingHeader>
        <LoadingHeader>
          <Placeholder width="100%" height="500px" />
        </LoadingHeader>
        <LoadingHeader>
          <Placeholder width="100%" height="120px" />
        </LoadingHeader>
      </LoadingGroupContent>
    </div>
  );
}

function LoadingHeader({children}: {children: ReactNode}) {
  return (
    <Flex
      align="center"
      justify="between"
      gap="xl"
      padding="lg xl"
      overflow="hidden"
      borderBottomColor="transparent.neutral.muted"
    >
      {children}
    </Flex>
  );
}

const LoadingGroupContent = styled('div')`
  min-height: 90vh;
  border: 1px solid ${p => p.theme.tokens.border.transparent.neutral.muted};
  background: ${p => p.theme.tokens.background.primary};
  border-radius: ${p => p.theme.radius.md};
`;
