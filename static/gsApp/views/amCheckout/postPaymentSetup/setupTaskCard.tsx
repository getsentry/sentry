import styled from '@emotion/styled';
import {motion} from 'motion/react';

import {Image} from '@sentry/scraps/image';
import {Container, Stack} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';
import {Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';
import {ONBOARDING_ENTER} from 'sentry/views/onboarding/animations';

// The design draws cards 386px wide. They are shown smaller, and their art with them.
const CARD_SCALE = 0.88;

export function scaledFromDesign(designPixels: number): `${number}px` {
  return `${Math.round(designPixels * CARD_SCALE)}px`;
}

const CARD_WIDTH = scaledFromDesign(386);
// Taller than the design's 541, for more room above the action.
const CARD_MIN_HEIGHT = scaledFromDesign(564);
const ILLUSTRATION_AREA_HEIGHT = scaledFromDesign(200);
// The least space between the art and the copy.
const COPY_TOP_GAP = scaledFromDesign(66);

interface SetupTaskCardProps {
  /**
   * The task's action, or what it shows once the task is done.
   */
  children: React.ReactNode;
  description: string;
  illustration: React.ReactNode;
  learnMoreUrl: string;
}

export function SetupTaskCard({
  children,
  description,
  illustration,
  learnMoreUrl,
}: SetupTaskCardProps) {
  return (
    <MotionStack
      width={CARD_WIDTH}
      maxWidth="100%"
      minHeight={CARD_MIN_HEIGHT}
      padding="2xl"
      background="primary"
      borderColor="primary"
      radius="xl"
      {...ONBOARDING_ENTER}
    >
      <Stack flexGrow={1} padding="xl 0 0">
        <Container position="relative" height={ILLUSTRATION_AREA_HEIGHT} flexShrink={0}>
          {illustration}
        </Container>
        {/* Takes the free space, so the copy sits just above the action. */}
        <Container flexGrow={1} minHeight={COPY_TOP_GAP} />
        <Stack gap="2xl">
          <Text size="lg" density="comfortable">
            {description}{' '}
            <ExternalLink href={learnMoreUrl}>{t('Learn more')}</ExternalLink>
          </Text>
          {children}
        </Stack>
      </Stack>
    </MotionStack>
  );
}

type Pixels = `${number}px`;

interface SetupTaskIllustrationProps {
  /**
   * Where the image sits in the design's pixels, measured from the top left of
   * the card's illustration area. It can reach outside the card.
   */
  height: Pixels;
  left: Pixels;
  src: string;
  top: Pixels;
  width: Pixels;
  cssTransform?: string;
}

export function SetupTaskIllustration({
  cssTransform,
  src,
  ...placement
}: SetupTaskIllustrationProps) {
  return (
    // Ignores the pointer so art that overflows a card never covers a button.
    <ScaledLayer position="absolute" inset="0" pointerEvents="none">
      <Container position="absolute" {...placement}>
        <TransformedImage
          src={src}
          alt=""
          height="100%"
          objectFit="contain"
          loading="eager"
          cssTransform={cssTransform}
        />
      </Container>
    </ScaledLayer>
  );
}

const ScaledLayer = styled(Container)`
  transform: scale(${CARD_SCALE});
  transform-origin: top left;
`;

const TransformedImage = styled(Image)<{cssTransform?: string}>`
  transform: ${p => p.cssTransform};
`;

const MotionStack = motion.create(Stack);
