import {
  createContext,
  useContext,
  useLayoutEffect,
  useRef,
  type ComponentType,
  type ReactNode,
} from 'react';
import styled from '@emotion/styled';
import {useDisclosure} from '@react-aria/disclosure';
import {usePress} from '@react-aria/interactions';
import {useDisclosureState} from '@react-stately/disclosure';
import {IconChevron} from '@sentry/icons/chevron';
import type {SVGIconProps} from '@sentry/icons/svgIcon';

import {Button} from '@sentry/scraps/button';
import {Container, Flex, Stack, type StackProps} from '@sentry/scraps/layout';
import {Heading} from '@sentry/scraps/text';

import {ResourceLink} from './resourceLink';

/**
 * The header's link out, as a group. A block either names a page in Sentry and
 * links to it with all three, or has no page of its own and passes none of
 * them — a chart Seer drew from a message is nothing but the card it sits in.
 * Splitting them apart would allow a label with nowhere to go.
 */
type SeerEmbedBlockLinkProps =
  | {
      /** Where the top-right link points — the resource's own page in Sentry. */
      href: string;
      /** Icon rendered before the top-right link's label. */
      icon: ComponentType<SVGIconProps>;
      /**
       * The top-right link's label: a fixed call to action naming the
       * destination ("View Dashboard"), not the resource's name — the name is
       * the `title`.
       */
      linkLabel: string;
    }
  | {href?: never; icon?: never; linkLabel?: never};

interface SeerEmbedBlockOwnProps {
  /** The preview this card frames, rendered inside the collapsible panel. */
  children: ReactNode;
  testId: string;
  /** The card's heading, top left. Plain text, not a link. */
  title: ReactNode;
  /**
   * Controls for the card's contents, at the far right of the header after
   * the link — for a host that frames its own content in the card, not for
   * describing the resource.
   */
  actions?: ReactNode;
  /** Sits between the title and the link, e.g. a copy button or view toggle. */
  badge?: ReactNode;
  /**
   * Whether the panel starts open. An embed whose preview is tall or slow to
   * load can ship collapsed.
   */
  defaultExpanded?: boolean;
  /**
   * Controls whether the panel is open. Use with `onExpandedChange`. When
   * omitted, the card manages its own state, starting from `defaultExpanded`.
   */
  expanded?: boolean;
  /** Spacing between the panel's own children. */
  gap?: StackProps['gap'];
  onExpandedChange?: (expanded: boolean) => void;
  /**
   * Inset around the panel's children. A preview that draws its own row
   * dividers, like an issue row, passes `"0"` so it sits flush in the card.
   */
  padding?: StackProps['padding'];
  /**
   * A compact status marker right after the title, e.g. a `StatusIndicator`
   * for whether the resource is enabled.
   */
  status?: ReactNode;
}

type SeerEmbedBlockProps = SeerEmbedBlockOwnProps & SeerEmbedBlockLinkProps;

/**
 * Controls the surface around a message hands to the block embed that opens it,
 * to sit at the end of that card's header instead of beside the card. See
 * `leadingEmbedActions` on `SeerMarkdown`.
 */
export interface SeerEmbedBlockHostActions {
  actions: ReactNode;
  /**
   * Called when a card takes the actions, so the host can drop its own copy.
   * Returns the release, called when the card unmounts. An embed that renders
   * no card never claims them, and the host keeps showing its own. Keep it
   * stable: a new function releases the actions and claims them again.
   */
  onClaim: () => () => void;
}

export const SeerEmbedBlockHostActionsContext =
  createContext<SeerEmbedBlockHostActions | null>(null);

/**
 * The fill of each card's header band. Hosts that place cards straight on a
 * secondary page, like investigations, set primary so the whole card reads as
 * one surface against the page.
 */
export const SeerEmbedBlockHeaderBackgroundContext = createContext<
  'primary' | 'secondary'
>('secondary');

/**
 * The chrome every Seer block embed shares: a bordered card whose header band
 * carries the resource's name and a collapse toggle on the left, and a link out
 * to the resource on the right. A block with no page of its own -- a chart the
 * model drew from data in the answer -- leaves the link off and keeps the rest.
 *
 * Splitting the name from the link is the point of the layout. The name says
 * what the block is about and doubles as the toggle's label, so the whole left
 * half of the header collapses the card; navigating away is a separate,
 * explicitly labelled target on the right that a reader can no longer trigger
 * by aiming at the title.
 *
 * The expand/collapse behavior comes from the same `@react-aria/disclosure`
 * hooks the core `Disclosure` is built on — `aria-expanded`/`aria-controls`
 * wiring and `hidden="until-found"` on the panel, so browser find-in-page still
 * reaches a collapsed preview. `Disclosure` itself is not used here because it
 * owns its row layout: a leading chevron and content indented to sit under the
 * title, neither of which this card's header band can express.
 */
export function SeerEmbedBlock({
  actions,
  badge,
  children,
  defaultExpanded = true,
  expanded,
  gap = 'md',
  href,
  icon,
  linkLabel,
  onExpandedChange,
  padding = 'lg',
  status,
  testId,
  title,
}: SeerEmbedBlockProps) {
  const panelRef = useRef<HTMLDivElement>(null);
  const state = useDisclosureState({
    defaultExpanded,
    isExpanded: expanded,
    onExpandedChange,
  });
  const {buttonProps, panelProps} = useDisclosure({}, state, panelRef);
  const hostActions = useContext(SeerEmbedBlockHostActionsContext);
  const onClaim = hostActions?.onClaim;
  const headerBackground = useContext(SeerEmbedBlockHeaderBackgroundContext);
  // A layout effect, so the host drops its own copy before the first paint.
  useLayoutEffect(() => onClaim?.(), [onClaim]);
  // `buttonProps` speaks react-aria's `onPress`; `usePress` turns that into the
  // DOM handlers a plain <button> understands. The two aria attributes are
  // forwarded by hand because `usePress` returns only press props.
  const {isDisabled, ...toggleProps} = buttonProps;
  const {pressProps} = usePress(toggleProps);

  return (
    <Container
      background="primary"
      borderColor="primary"
      containerType="inline-size"
      data-test-id={testId}
      overflow="hidden"
      radius="md"
      width="100%"
    >
      <HeaderRow
        align="center"
        background={headerBackground}
        gap="md"
        justify="between"
        padding="sm md"
        wrap="wrap"
      >
        <ToggleButton
          {...pressProps}
          aria-controls={toggleProps['aria-controls']}
          aria-expanded={toggleProps['aria-expanded']}
          disabled={isDisabled}
          size="zero"
          variant="transparent"
        >
          <Flex align="center" gap="xs" minWidth="0">
            <Heading as="h3" ellipsis size="md">
              {title}
            </Heading>
            {status}
            <IconChevron direction={state.isExpanded ? 'up' : 'down'} size="xs" />
          </Flex>
        </ToggleButton>
        <Flex align="center" gap="md" wrap="wrap">
          {badge}
          {href ? <ResourceLink icon={icon} href={href} title={linkLabel} /> : null}
          {actions}
          {hostActions?.actions}
        </Flex>
      </HeaderRow>
      {/* The panel's padding sits on an inner element, not on the element
          `panelProps` hides. `hidden="until-found"` hides contents through
          `content-visibility`, which leaves the hidden element's own padding box
          behind -- padding out here would strand an empty strip under the header
          of every collapsed card. */}
      <Container {...panelProps} ref={panelRef}>
        <Stack gap={gap} padding={padding}>
          {/* An embed nested in this card does not open the message. */}
          <SeerEmbedBlockHostActionsContext.Provider value={null}>
            {children}
          </SeerEmbedBlockHostActionsContext.Provider>
        </Stack>
      </Container>
    </Container>
  );
}

// The row, not the button, owns the hover state so the whole header lights up
// as one collapse target rather than a patch behind the title alone.
const HeaderRow = styled(Flex)`
  &:hover {
    background: ${p => p.theme.tokens.interactive.transparent.neutral.background.hover};
  }
`;

/**
 * The toggle takes the header's free space, so the click target is the whole
 * left half of the row rather than just the words; the link on the right keeps
 * its own, narrower target. `size="zero"` strips the button's padding so the
 * title lines up with the panel's content below it.
 */
const ToggleButton = styled(Button)`
  flex: 1 1 auto;
  justify-content: flex-start;
  min-width: 0;

  /* HeaderRow owns the row's hover background; suppress the button's own so it
   * never paints a second, nested patch on top. */
  &&:hover,
  &&:active {
    background-color: transparent;
  }
`;
