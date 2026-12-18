import {motion} from 'motion/react';

import {Container, Flex, Stack} from '@sentry/scraps/layout';

import {ONBOARDING_STAGGER} from 'sentry/views/onboarding/animations';

import {SubscriptionLoadingFallback} from 'getsentry/components/subscriptionLoadingFallback';
import {useSubscription} from 'getsentry/hooks/useSubscription';

import {InviteTeammatesTask} from './inviteTeammatesTask';
import {SETUP_PAGE_WIDTH} from './postPaymentHeader';
import {scaledFromDesign} from './setupTaskCard';

const SIDE_CARD_OFFSET = scaledFromDesign(59);
// Room for the art that rises above a card, once the cards stack in one column.
const STACKED_CARD_OFFSET = '140px';

export function PostPaymentSetup() {
  const subscription = useSubscription();

  // The invite card follows the member count, so wait for the subscription.
  if (!subscription) {
    return <SubscriptionLoadingFallback />;
  }
  // The person who paid is one member, so more than one means the team has started.
  const hasTeammates = (subscription.totalMembers ?? 0) > 1;

  return (
    <Flex width="100%" justify="center" padding="0 2xl 2xl">
      <MotionFlex
        width="100%"
        maxWidth={SETUP_PAGE_WIDTH}
        direction={{zero: 'column', '5xl': 'row'}}
        align={{zero: 'center', '5xl': 'start'}}
        justify="between"
        {...ONBOARDING_STAGGER}
      >
        <SetupTaskSlot sideBySideOffset={SIDE_CARD_OFFSET}>
          <InviteTeammatesTask hasTeammates={hasTeammates} />
        </SetupTaskSlot>
      </MotionFlex>
    </Flex>
  );
}

interface SetupTaskSlotProps {
  children: React.ReactNode;
  /**
   * How far down the card sits when the cards are side by side.
   */
  sideBySideOffset: `${number}px`;
}

function SetupTaskSlot({children, sideBySideOffset}: SetupTaskSlotProps) {
  return (
    <Stack maxWidth="100%">
      <Container
        height={{zero: STACKED_CARD_OFFSET, '5xl': sideBySideOffset}}
        flexShrink={0}
      />
      {children}
    </Stack>
  );
}

const MotionFlex = motion.create(Flex);
