import {IconSentry} from '@sentry/icons/sentry';

import {Container, Flex, Stack} from '@sentry/scraps/layout';

// Three cards and the gaps between them.
export const SETUP_PAGE_WIDTH = '1092px';

// The height of a button, so the mark stays put whether or not there are actions.
const HEADER_HEIGHT = '36px';
const HEADER_TOP_SPACE = '48px';

interface PostPaymentHeaderProps {
  actions: React.ReactNode;
}

export function PostPaymentHeader({actions}: PostPaymentHeaderProps) {
  return (
    <Stack as="header" align="center" padding="0 2xl 2xl" edgeGutter="2xl">
      <Container height={HEADER_TOP_SPACE} />
      <Flex
        width="100%"
        maxWidth={SETUP_PAGE_WIDTH}
        minHeight={HEADER_HEIGHT}
        align="center"
        justify="between"
      >
        <IconSentry size="xl" />
        <Flex align="center" gap="md">
          {actions}
        </Flex>
      </Flex>
    </Stack>
  );
}
