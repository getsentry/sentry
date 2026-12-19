import styled from '@emotion/styled';
import {IconCircleCheckmark} from '@sentry/icons/circleCheckmark';
import {motion} from 'motion/react';

import {LinkButton} from '@sentry/scraps/button';
import {Image} from '@sentry/scraps/image';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';
import {Text} from '@sentry/scraps/text';

import {Placeholder} from 'sentry/components/placeholder';
import {t} from 'sentry/locale';
import {ONBOARDING_ENTER} from 'sentry/views/onboarding/animations';

// The design draws cards 386px wide. They are shown smaller, and their art with them.
const CARD_SCALE = 0.88;

export function scaledFromDesign(designPixels: number): `${number}px` {
  return `${Math.round(designPixels * CARD_SCALE)}px`;
}

const CARD_WIDTH = scaledFromDesign(386);
// Taller than the design's 541, for more room around the logos and above the action.
const CARD_MIN_HEIGHT = scaledFromDesign(564);
const ILLUSTRATION_AREA_HEIGHT = scaledFromDesign(200);
// The least space between the art and the copy.
const COPY_TOP_GAP = scaledFromDesign(66);
const LOGO_SIZE = '24px';
// The least space around the logos, so they never crowd the art or the copy.
const LOGOS_MIN_SPACE = '80px';
// The height of the action button, so a card does not jump as its action loads or completes.
const TASK_ACTION_HEIGHT = '36px';

interface SetupTaskCardProps {
  /**
   * The task's action, or what it shows once the task is done.
   */
  children: React.ReactNode;
  description: string;
  illustration: React.ReactNode;
  learnMoreUrl: string;
  /**
   * Logos of the providers the task connects to, centered between the art and the copy.
   */
  logos?: {
    /**
     * Where the art visibly ends, in the design's pixels from the top of the
     * illustration area. It differs per image, so it is measured from each.
     */
    artBottom: number;
    content: React.ReactNode;
  };
}

export function SetupTaskCard({
  children,
  description,
  illustration,
  learnMoreUrl,
  logos,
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
        <Container
          position="relative"
          height={logos ? scaledFromDesign(logos.artBottom) : ILLUSTRATION_AREA_HEIGHT}
          flexShrink={0}
        >
          {illustration}
        </Container>
        {/* Takes the free space, so the copy sits just above the action. */}
        {logos ? (
          <Flex flexGrow={1} align="center" justify="center" minHeight={LOGOS_MIN_SPACE}>
            {logos.content}
          </Flex>
        ) : (
          <Container flexGrow={1} minHeight={COPY_TOP_GAP} />
        )}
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

export function SetupTaskPending() {
  return <Placeholder height={TASK_ACTION_HEIGHT} />;
}

interface SetupTaskConnectedProps {
  manageUrl: string;
}

export function SetupTaskConnected({manageUrl}: SetupTaskConnectedProps) {
  return (
    <Stack>
      <LinkButton variant="transparent" to={manageUrl}>
        {t('Manage integrations')}
      </LinkButton>
      <Flex align="center" justify="center" gap="md" minHeight={TASK_ACTION_HEIGHT}>
        <IconCircleCheckmark size="sm" variant="success" />
        <Text bold variant="success">
          {t('Connected')}
        </Text>
      </Flex>
    </Stack>
  );
}

interface SetupTaskLogo {
  name: string;
  source: string;
}

interface SetupTaskLogosProps {
  /**
   * Only the logos' shapes are drawn, all in one muted color.
   */
  logos: SetupTaskLogo[];
  /**
   * Text after the logos, such as "and more".
   */
  note?: string;
}

export function SetupTaskLogos({logos, note}: SetupTaskLogosProps) {
  return (
    // The note sits closer and smaller than the logos, so it reads as part of the row.
    <Flex align="center" gap="md">
      <Flex align="center" gap="xl">
        {logos.map(({name, source}) => (
          <LogoShape key={name} source={source} aria-hidden />
        ))}
      </Flex>
      {note && (
        <Text size="md" variant="muted">
          {note}
        </Text>
      )}
    </Flex>
  );
}

// Draws the logo's shape in one color, so logos from different sources match.
const LogoShape = styled('span')<{source: string}>`
  flex-shrink: 0;
  width: ${LOGO_SIZE};
  height: ${LOGO_SIZE};
  color: ${p => p.theme.tokens.content.disabled};
  background-color: currentColor;
  mask: url(${p => p.source}) center / contain no-repeat;
`;

const TransformedImage = styled(Image)<{cssTransform?: string}>`
  transform: ${p => p.cssTransform};
`;

const MotionStack = motion.create(Stack);
