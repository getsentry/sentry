import {useEffect, useRef, useState} from 'react';
import type {ReactNode, RefObject} from 'react';
import {keyframes} from '@emotion/react';
import styled from '@emotion/styled';
import {IconSeer} from '@sentry/icons/seer';

import seerArmLeft from 'sentry-images/spot/seer-arm-left.svg';
import seerArmRight from 'sentry-images/spot/seer-arm-right.svg';
import seerBeamBubbles from 'sentry-images/spot/seer-beam-bubbles.svg';
import seerBeamScan from 'sentry-images/spot/seer-beam-scan.svg';
import seerBeam from 'sentry-images/spot/seer-beam.svg';
import seerCharacter from 'sentry-images/spot/seer-character.svg';
import seerEye from 'sentry-images/spot/seer-eye.svg';

import {Button} from '@sentry/scraps/button';
import {Image} from '@sentry/scraps/image';
import {Container, Grid, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';
import {ToggleCard} from '@sentry/scraps/toggleCard';
import {useMedia} from '@sentry/scraps/useMedia';

import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {t, tct} from 'sentry/locale';
import type {ChatSuggestionsState} from 'sentry/views/seerExplorer/hooks/useChatSuggestions';
import type {ChatSuggestion, SeerExplorerRunId} from 'sentry/views/seerExplorer/types';

const SUGGESTION_PLACEHOLDERS: readonly [string, string, string] = [
  t('Finding suggested questions about this page…'),
  t('Preparing useful questions for this page…'),
  t('Finding useful questions about your application…'),
];
const DRAFT_STAGGER_MS = 35;

interface EmptyStateProps {
  composerRef?: RefObject<HTMLDivElement | null>;
  errorStatusCode?: number | null;
  hasDraft?: boolean;
  /** The conversation could not be loaded: the request failed, or it came back errored. */
  isError?: boolean;
  isLoading?: boolean;
  /** Resets to a fresh session. Rendered as the recovery action on error states. */
  onStartNewChat?: () => void;
  onSuggestionClick?: (suggestion: ChatSuggestion, position: number) => void;
  runId?: SeerExplorerRunId | null;
  suggestions?: ChatSuggestionsState;
}

export function EmptyState({
  isLoading = false,
  isError = false,
  errorStatusCode = null,
  runId,
  onStartNewChat,
  onSuggestionClick,
  suggestions,
  composerRef,
  hasDraft = false,
}: EmptyStateProps) {
  const runIdDisplay = runId?.toString() ?? 'null';

  if (isError) {
    // Checked before `isLoading`: a failed load can still be polling with
    // backoff, and a spinner there would sit next to a disabled composer
    // with no way out.
    return (
      <EmptyStateBody>
        <IconSeer size="xl" />
        <Container marginTop="xl" maxWidth="300px">
          <Text as="div" align="center" variant="secondary" density="comfortable">
            {errorStatusCode === 404
              ? tct('Session not found (run_id=[runIdDisplay]).', {runIdDisplay})
              : t('There was a problem loading the conversation.')}
          </Text>
        </Container>
        {onStartNewChat && (
          // The composer is disabled on this screen: sending would post into the
          // run that just failed rather than open a fresh one, so this is the way out.
          <Container marginTop="xl" maxWidth="300px">
            <Text as="div" align="center" variant="secondary" density="comfortable">
              <Button variant="link" size="zero" onClick={onStartNewChat}>
                {t('Start a new chat')}
              </Button>
            </Text>
          </Container>
        )}
      </EmptyStateBody>
    );
  }

  if (isLoading) {
    return (
      <EmptyStateBody>
        <LoadingIndicator size={32} />
        <Container marginTop="xl" maxWidth="300px">
          <Text as="div" align="center" variant="secondary" density="comfortable">
            {t('Ask Seer anything about your application.')}
          </Text>
        </Container>
      </EmptyStateBody>
    );
  }

  return (
    <SeerScene
      composerRef={composerRef}
      hasDraft={hasDraft}
      onSuggestionClick={onSuggestionClick}
      suggestions={suggestions}
    />
  );
}

function EmptyStateBody({children, overflow}: {children: ReactNode; overflow?: 'clip'}) {
  return (
    // Scrolls on its own, from the top, when the panel is too short for it. The transcript's
    // scroller sticks to its bottom, which would crop the artwork whenever an alert above the
    // composer takes some of the panel's height.
    <Stack flex="1" minHeight="0" overflowY="auto" overscrollBehavior="contain">
      <Stack
        flex="1"
        align="center"
        justify="center"
        padding={{zero: 'xl', '2xs': '3xl'}}
        style={{overflow}}
      >
        {children}
      </Stack>
    </Stack>
  );
}

function SeerScene({
  composerRef,
  hasDraft,
  onSuggestionClick,
  suggestions,
}: Pick<EmptyStateProps, 'composerRef' | 'onSuggestionClick' | 'suggestions'> & {
  hasDraft: boolean;
}) {
  const sceneRef = useRef<HTMLDivElement>(null);
  const characterRef = useRef<HTMLDivElement>(null);
  const [hasDrafted, setHasDrafted] = useState(hasDraft);
  if (hasDraft && !hasDrafted) {
    setHasDrafted(true);
  }
  useSeerFocusOffset({characterRef, sceneRef});
  useSeerGaze({characterRef, composerRef});

  const sortedSuggestions =
    suggestions && !suggestions.isLoading
      ? suggestions.suggestions.toSorted((a, b) => a.text.length - b.text.length)
      : [];
  const [shortest, medium, ...longer] = sortedSuggestions;
  const orderedSuggestions =
    shortest && medium ? [medium, shortest, ...longer] : sortedSuggestions;
  const suggestionCount = getSuggestionCount(suggestions);

  return (
    // Clipped so the character's focus offset and float never scroll the panel.
    <EmptyStateBody overflow="clip">
      <Grid
        ref={sceneRef}
        position="relative"
        width="100%"
        maxWidth="360px"
        columns="1fr"
      >
        <FloatingCharacter
          ref={characterRef}
          $focused={hasDraft}
          area="1 / 1"
          alignSelf="start"
          position="relative"
          pointerEvents="none"
          aria-hidden
        >
          <Arm
            position="absolute"
            inset="0"
            $side="left"
            $focused={hasDraft}
            $hasDrafted={hasDrafted}
          >
            <Image data-arm-reaction="" src={seerArmLeft} alt="" loading="eager" />
          </Arm>
          <Arm
            position="absolute"
            inset="0"
            $side="right"
            $focused={hasDraft}
            $hasDrafted={hasDrafted}
          >
            <Image data-arm-reaction="" src={seerArmRight} alt="" loading="eager" />
          </Arm>
          <EyeSocket position="absolute" inset="0">
            <Pupil
              position="absolute"
              left="44.03%"
              top="16.91%"
              width="13.17%"
              radius="full"
            />
          </EyeSocket>
          <Face position="relative">
            <Image src={seerCharacter} alt="" loading="eager" />
          </Face>
          <Beam position="absolute" inset="0">
            <Image src={seerBeam} alt="" loading="eager" />
          </Beam>
          <BeamScan data-beam-scan="" position="absolute" inset="0" />
          <BeamBubbles
            $focused={hasDraft}
            $delay={120 + suggestionCount * DRAFT_STAGGER_MS}
            position="absolute"
            inset="0"
          >
            <Image data-beam-bubbles="" src={seerBeamBubbles} alt="" loading="eager" />
          </BeamBubbles>
        </FloatingCharacter>
        <SuggestionContent
          aria-hidden={hasDraft || undefined}
          inert={hasDraft}
          area="1 / 1"
          position="relative"
          alignSelf="start"
          align="center"
          gap="lg"
          paddingBottom="lg"
        >
          <DraftExtras width="100%" $hidden={hasDraft}>
            <BeamCaption
              as="div"
              size="md"
              align="center"
              variant="secondary"
              density="comfortable"
            >
              {t('Ask Seer anything about your application.')}
            </BeamCaption>
          </DraftExtras>
          {onSuggestionClick && suggestions && (
            <Stack
              width="100%"
              gap="md"
              role="group"
              aria-label={t('Suggested questions')}
              aria-hidden={suggestions.isLoading || undefined}
            >
              {Array.from({length: suggestionCount}, (_, index) => {
                const suggestion = suggestions.isLoading
                  ? undefined
                  : orderedSuggestions[index];
                return (
                  <DraftExtras
                    key={index}
                    // Out of reach without disabling the card, so only its text changes
                    // when the question arrives.
                    inert={!suggestion}
                    $hidden={hasDraft}
                    $offset={-12}
                    $delay={index * DRAFT_STAGGER_MS}
                    $returnDelay={(suggestionCount - index) * DRAFT_STAGGER_MS}
                  >
                    <SuggestionItem
                      suggestion={suggestion}
                      position={index}
                      onClick={onSuggestionClick}
                    />
                  </DraftExtras>
                );
              })}
            </Stack>
          )}
        </SuggestionContent>
      </Grid>
    </EmptyStateBody>
  );
}

/** The part of the artwork that shows the character; the rest is beam. */
const CHARACTER_HEIGHT_RATIO = 0.35;
/** How far the character moves toward the panel's center while the user drafts. */
const FOCUS_PULL = 0.25;

/** Sets `--seer-focus-y`, the drafting offset that moves the character toward the panel's center. */
function useSeerFocusOffset({
  characterRef,
  sceneRef,
}: {
  characterRef: RefObject<HTMLDivElement | null>;
  sceneRef: RefObject<HTMLDivElement | null>;
}) {
  useEffect(() => {
    const characterElement = characterRef.current;
    const sceneElement = sceneRef.current;
    const ownerWindow = characterElement?.ownerDocument.defaultView;
    if (!characterElement || !sceneElement || !ownerWindow) {
      return;
    }
    const panelElement =
      characterElement.closest('[data-seer-explorer-root]') ?? sceneElement;

    const updateLayout = () => {
      const panelBounds = panelElement.getBoundingClientRect();
      const sceneBounds = sceneElement.getBoundingClientRect();
      const characterCenter =
        (characterElement.clientHeight * CHARACTER_HEIGHT_RATIO) / 2;
      const offset =
        panelBounds.top + panelBounds.height / 2 - sceneBounds.top - characterCenter;
      characterElement.style.setProperty('--seer-focus-y', `${offset * FOCUS_PULL}px`);
    };

    const resizeObserver = new ownerWindow.ResizeObserver(updateLayout);
    resizeObserver.observe(sceneElement);
    resizeObserver.observe(characterElement);
    resizeObserver.observe(panelElement);
    ownerWindow.addEventListener('resize', updateLayout);
    updateLayout();
    return () => {
      resizeObserver.disconnect();
      ownerWindow.removeEventListener('resize', updateLayout);
    };
  }, [characterRef, sceneRef]);
}

/** Points the character's pupil at the composer caret while it has focus, else the pointer. */
function useSeerGaze({
  characterRef,
  composerRef,
}: {
  characterRef: RefObject<HTMLDivElement | null>;
  composerRef: RefObject<HTMLDivElement | null> | undefined;
}) {
  const prefersReducedMotion = useMedia('(prefers-reduced-motion: reduce)');

  useEffect(() => {
    const characterElement = characterRef.current;
    const ownerDocument = characterElement?.ownerDocument;
    const ownerWindow = ownerDocument?.defaultView;
    // The pupil only moves when motion is allowed, so there is nothing to track.
    if (prefersReducedMotion || !characterElement || !ownerDocument || !ownerWindow) {
      return;
    }
    let pointer: Pick<PointerEvent, 'clientX' | 'clientY'> | null = null;

    function setPupil({x, y}: {x: number; y: number}) {
      characterElement?.style.setProperty('--pupil-x', `${x}px`);
      characterElement?.style.setProperty('--pupil-y', `${y}px`);
    }

    function updateGaze() {
      const target = getComposerCaretPoint(composerRef?.current ?? null) ?? pointer;
      setPupil(
        target && characterElement
          ? getPupilOffset(characterElement.getBoundingClientRect(), target)
          : {x: 0, y: 0}
      );
    }

    function handlePointerMove(event: PointerEvent) {
      if (event.pointerType === 'touch') {
        return;
      }
      pointer = {clientX: event.clientX, clientY: event.clientY};
      updateGaze();
    }

    function handlePointerLeave() {
      pointer = null;
      updateGaze();
    }

    function resetPupil() {
      setPupil({x: 0, y: 0});
    }

    // The character moves when its focus offset or the panel's size changes.
    function handleCharacterTransitionEnd(event: TransitionEvent) {
      if (event.target === characterElement && event.propertyName === 'translate') {
        updateGaze();
      }
    }

    const resizeObserver = new ownerWindow.ResizeObserver(updateGaze);
    resizeObserver.observe(characterElement);
    ownerDocument.addEventListener('pointermove', handlePointerMove, {passive: true});
    const caretEvents = [
      'selectionchange',
      'focusin',
      'focusout',
      'input',
      'keyup',
      'scroll',
    ];
    for (const event of caretEvents) {
      ownerDocument.addEventListener(event, updateGaze, true);
    }
    ownerDocument.addEventListener('pointerleave', handlePointerLeave);
    ownerWindow.addEventListener('blur', resetPupil);
    ownerWindow.addEventListener('resize', updateGaze);
    characterElement.addEventListener('transitionend', handleCharacterTransitionEnd);
    updateGaze();
    return () => {
      resizeObserver.disconnect();
      ownerDocument.removeEventListener('pointermove', handlePointerMove);
      for (const event of caretEvents) {
        ownerDocument.removeEventListener(event, updateGaze, true);
      }
      ownerDocument.removeEventListener('pointerleave', handlePointerLeave);
      ownerWindow.removeEventListener('blur', resetPupil);
      ownerWindow.removeEventListener('resize', updateGaze);
      characterElement.removeEventListener('transitionend', handleCharacterTransitionEnd);
    };
  }, [characterRef, composerRef, prefersReducedMotion]);
}

function getSuggestionCount(suggestions: ChatSuggestionsState | undefined) {
  return suggestions?.isLoading
    ? SUGGESTION_PLACEHOLDERS.length
    : (suggestions?.suggestions.length ?? 0);
}

/** How long the suggestion cards take to leave once a draft starts, so later items can follow. */
export function getSuggestionsExitDelay(suggestions: ChatSuggestionsState | undefined) {
  return getSuggestionCount(suggestions) * DRAFT_STAGGER_MS;
}

export function getPupilOffset(
  bounds: Pick<DOMRect, 'x' | 'y' | 'width' | 'height'>,
  pointer: Pick<PointerEvent, 'clientX' | 'clientY'>
) {
  return {
    x: Math.max(
      -3,
      Math.min(3, (pointer.clientX - bounds.x - bounds.width * 0.506) / 50)
    ),
    y: Math.max(
      -2,
      Math.min(2, (pointer.clientY - bounds.y - bounds.height * 0.184) / 75)
    ),
  };
}

function getComposerCaretPoint(editor: HTMLDivElement | null) {
  if (!editor) {
    return null;
  }
  if (editor.ownerDocument.activeElement !== editor) {
    return null;
  }
  const selection = editor.ownerDocument.getSelection();
  if (selection?.focusNode && editor.contains(selection.focusNode)) {
    const node = selection.focusNode;
    // Safari can report a stale focusOffset after the composer's DOM changes,
    // and setStart throws an IndexSizeError when the offset is out of range.
    const nodeLength =
      node.nodeType === Node.TEXT_NODE || node.nodeType === Node.COMMENT_NODE
        ? (node.textContent?.length ?? 0)
        : node.childNodes.length;
    const range = editor.ownerDocument.createRange();
    range.setStart(node, Math.min(selection.focusOffset, nodeLength));
    range.collapse(true);
    const rect = range.getBoundingClientRect();
    if (rect?.height) {
      return {clientX: rect.left, clientY: rect.top + rect.height / 2};
    }
  }
  const bounds = editor.getBoundingClientRect();
  const style = editor.ownerDocument.defaultView?.getComputedStyle(editor);
  if (!style) {
    return null;
  }
  return {
    clientX: bounds.left + (parseFloat(style.paddingLeft) || 0),
    clientY:
      bounds.top +
      (parseFloat(style.paddingTop) || 0) +
      (parseFloat(style.lineHeight) || parseFloat(style.fontSize) || 0) / 2,
  };
}

function SuggestionItem({
  suggestion,
  position,
  onClick,
}: {
  onClick: (suggestion: ChatSuggestion, position: number) => void;
  position: number;
  suggestion: ChatSuggestion | undefined;
}) {
  // Kept after the question goes away, so it can fade out instead of vanishing.
  const [lastText, setLastText] = useState(suggestion?.text);
  if (suggestion && suggestion.text !== lastText) {
    setLastText(suggestion.text);
  }
  const isPending = !suggestion;
  const placeholder = SUGGESTION_PLACEHOLDERS[position] ?? SUGGESTION_PLACEHOLDERS[0];

  return (
    <ToggleCard
      data-suggestion-card=""
      variant="button"
      padding="md lg"
      aria-label={suggestion?.text}
      onClick={() => {
        if (suggestion) {
          onClick(suggestion, position);
        }
      }}
    >
      <Grid align="center" justifyItems="center" minHeight="48px">
        <SuggestionText
          aria-hidden={!isPending}
          $shown={isPending}
          $delay={0}
          as="div"
          size="md"
          align="center"
          density="comfortable"
          wrap="normal"
          textWrap="pretty"
        >
          {placeholder}
        </SuggestionText>
        <SuggestionText
          aria-hidden={isPending}
          $shown={!isPending}
          $delay={position * 80}
          as="div"
          size="md"
          align="center"
          density="comfortable"
          wrap="normal"
          textWrap="pretty"
        >
          {lastText}
        </SuggestionText>
      </Grid>
    </ToggleCard>
  );
}

/** Both texts share one cell, so the card keeps its size while they cross-fade. */
const SuggestionText = styled(Text)<{$delay: number; $shown: boolean}>`
  grid-area: 1 / 1;
  opacity: ${p => (p.$shown ? 1 : 0)};

  @media (prefers-reduced-motion: no-preference) {
    transition: opacity ${p => (p.$shown ? 230 : 120)}ms ease-out
      ${p => (p.$shown ? p.$delay : 0)}ms;
  }
`;

const float = keyframes`
  0%, 100% { transform: translateY(0); }
  50% { transform: translateY(-5px); }
`;

const armDrift = keyframes`
  0%, 100% { transform: rotate(0); }
  50% { transform: rotate(var(--arm-tilt)) translateY(1px); }
`;

const armKick = keyframes`
  0%, 75%, 100% { transform: rotate(0); }
  12% { transform: rotate(var(--arm-anticipation)); }
  36% { transform: rotate(var(--arm-pull)); }
  88% { transform: rotate(var(--arm-overshoot)); }
`;

const armReturn = keyframes`
  0%, 100% { transform: rotate(0); }
  12% { transform: rotate(calc(-1 * var(--arm-anticipation))); }
  36% { transform: rotate(calc(-1 * var(--arm-pull))); }
`;

const scan = keyframes`
  0% { transform: translateY(-50%) scale(0.2); opacity: 0; }
  15% { opacity: 0.45; }
  80% { opacity: 0.8; }
  100% { transform: translateY(450%) scale(1); opacity: 0; }
`;

export const DraftExtras = styled(Stack)<{
  $hidden: boolean;
  $delay?: number;
  $offset?: number;
  $returnDelay?: number;
}>`
  opacity: ${p => (p.$hidden ? 0 : 1)};
  visibility: ${p => (p.$hidden ? 'hidden' : 'visible')};

  @media (prefers-reduced-motion: no-preference) {
    transform: ${p => (p.$hidden ? `translateY(${p.$offset ?? 0}px)` : 'none')};
    transition:
      opacity ${p => (p.$hidden ? 120 : 230)}ms ease-out
        ${p => (p.$hidden ? (p.$delay ?? 0) : (p.$returnDelay ?? 0))}ms,
      transform ${p => (p.$hidden ? 120 : 230)}ms cubic-bezier(0.2, 0.8, 0.2, 1)
        ${p => (p.$hidden ? (p.$delay ?? 0) : (p.$returnDelay ?? 0))}ms,
      visibility 0s linear ${p => (p.$hidden ? 120 + (p.$delay ?? 0) : 0)}ms;
  }
`;

// eslint-disable-next-line @sentry/scraps/prefer-primitives -- The offset scales with the beam SVG's aspect ratio.
const SuggestionContent = styled(Stack)`
  padding-top: calc(237.4 / 170.58 * 43%);
`;

const Arm = styled(Container)<{
  $focused: boolean;
  $hasDrafted: boolean;
  $side: 'left' | 'right';
}>`
  z-index: 0;
  transform-origin: ${p => (p.$side === 'left' ? '37.4% 27%' : '63.2% 27%')};
  --arm-tilt: ${p => (p.$side === 'left' ? '1.5deg' : '-1.5deg')};
  --arm-anticipation: ${p => (p.$side === 'left' ? '0.75deg' : '-0.75deg')};
  --arm-pull: ${p => (p.$side === 'left' ? '3.5deg' : '-3.5deg')};
  --arm-overshoot: ${p => (p.$side === 'left' ? '-0.5deg' : '0.5deg')};

  @media (prefers-reduced-motion: no-preference) {
    animation: ${armDrift} ${p => (p.$side === 'left' ? '5.2s' : '4.6s')} ease-in-out
      infinite;
    animation-delay: ${p => (p.$side === 'left' ? '-1s' : '-2.4s')};

    [data-arm-reaction] {
      transform-origin: inherit;
      animation: ${p => (p.$focused ? armKick : p.$hasDrafted ? armReturn : 'none')}
        ${p => (p.$side === 'left' ? '780ms' : '820ms')} ease-in-out both;
    }
  }
`;

const FloatingCharacter = styled(Container)<{$focused: boolean}>`
  isolation: isolate;
  scale: 0.85;
  transform-origin: top center;

  @media (prefers-reduced-motion: no-preference) {
    animation: ${float} 6s ease-in-out infinite;
    translate: 0 ${p => (p.$focused ? 'var(--seer-focus-y, 16px)' : '0')};
    transition: translate ${p => (p.$focused ? '720ms' : '620ms')}
      cubic-bezier(0.2, 0.8, 0.2, 1) ${p => (p.$focused ? '120ms' : '0ms')};
  }
`;

const EyeSocket = styled(Container)`
  z-index: 1;
  /* oxlint-disable-next-line @sentry/scraps/prefer-tokens -- The eye socket is part of the Seer illustration and stays white in every color scheme. */
  background: #fff;
  mask: url('${seerEye}') center / 100% 100% no-repeat;
`;

const Face = styled(Container)`
  z-index: 2;
`;

const Beam = styled(Container)`
  z-index: 3;
  --beam-opacity: ${p => (p.theme.type === 'dark' ? 0.4 : 1)};
  opacity: var(--beam-opacity);
`;

const BeamBubbles = styled(Beam)<{$delay: number; $focused: boolean}>`
  opacity: ${p => (p.$focused ? 'var(--beam-opacity)' : 0)};
  visibility: ${p => (p.$focused ? 'visible' : 'hidden')};

  @media (prefers-reduced-motion: no-preference) {
    transition: opacity 240ms ease-out ${p => (p.$focused ? p.$delay : 0)}ms;
  }

  @media (prefers-reduced-motion: reduce) {
    display: none;
  }
`;

const BeamCaption = styled(Text)`
  mix-blend-mode: luminosity;
`;

const Pupil = styled(Container)`
  aspect-ratio: 1;
  background: #181225;
  /* oxlint-disable-next-line @sentry/scraps/prefer-tokens -- The pupil outline is part of the Seer illustration and stays black in every color scheme. */
  border: 1px solid #000;

  @media (prefers-reduced-motion: no-preference) {
    transform: translate(var(--pupil-x, 0px), var(--pupil-y, 0px));
    transition: transform 150ms ease-out;
  }
`;

const BeamScan = styled(Container)`
  z-index: 4;
  mask: url('${seerBeam}') center / 100% 100% no-repeat;

  &::after {
    content: '';
    display: block;
    position: absolute;
    top: 21%;
    width: 100%;
    height: 16%;
    opacity: 0;
    background: url('${seerBeamScan}') center / 100% 100% no-repeat;

    @media (prefers-reduced-motion: no-preference) {
      animation: ${scan} 6s ease-in-out infinite;
    }
  }
`;
