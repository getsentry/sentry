import styled from '@emotion/styled';
import {IconClose} from '@sentry/icons/close';

import {Button} from '@sentry/scraps/button';
import {Tooltip} from '@sentry/scraps/tooltip';

import {SEER_AUTOFIX_STEP_ICONS} from 'sentry/components/seer/markdown/embeds/embedIcons';
import {t} from 'sentry/locale';
import {
  CONTEXT_CHIP_ICONS,
  getContextChipLabel,
  groupContextChips,
  type ContextChip,
} from 'sentry/views/seerExplorer/contextChips';
import {hasStructuredPageContext} from 'sentry/views/seerExplorer/hooks/usePageContextCapture';
import {useSeerExplorerChatState} from 'sentry/views/seerExplorer/seerExplorerChatStateContext';
import {useSeerExplorerContext} from 'sentry/views/seerExplorer/useSeerExplorerContext';
import {usePageRouteString} from 'sentry/views/seerExplorer/utils';

import {ComposerPill} from './seerSelectionToggle';

/**
 * Shows what "Ask Seer" entry points attached to the next message, one chip per
 * type with the number of items of that type, each with a control to detach
 * them. Renders nothing while none is attached, or on pages whose page context
 * can't carry the chips, like the table selection's tag.
 */
export function SeerContextChips({onRemove}: {onRemove?: () => void}) {
  const {contextChips} = useSeerExplorerChatState();
  const {removeContextChip} = useSeerExplorerContext();
  const route = usePageRouteString();

  if (!hasStructuredPageContext(route)) {
    return null;
  }

  return groupContextChips(contextChips).map(({type, items}) => (
    <SeerContextChip
      key={type}
      items={items}
      onRemove={() => {
        removeContextChip(type);
        // The button goes away with the chip, so focus would otherwise be lost.
        onRemove?.();
      }}
    />
  ));
}

/** The chip for the attached items of one type. */
export function SeerContextChip({
  items,
  onRemove,
}: {
  items: ContextChip[];
  onRemove: () => void;
}) {
  const [first] = items;
  if (!first) {
    return null;
  }
  const Icon =
    first.type === 'autofix-step'
      ? SEER_AUTOFIX_STEP_ICONS[first.step]
      : CONTEXT_CHIP_ICONS[first.type];
  const label = getContextChipLabel(first.type, items.length);

  return (
    <Tooltip
      skipWrapper
      title={
        items.length === 1 && first.title
          ? t('Seer sees "%s" with your next message.', first.title)
          : t('Seer sees %s with your next message.', label)
      }
    >
      <ComposerPill
        role="group"
        aria-label={label}
        variant="info"
        icon={<Icon />}
        hasTrailingControl
      >
        {label}
        <DismissButton
          size="zero"
          variant="transparent"
          icon={<IconClose />}
          aria-label={t('Remove %s from context', label)}
          onClick={onRemove}
        />
      </ComposerPill>
    </Tooltip>
  );
}

// A 24px square, the target size WCAG asks for, filling the pill's height and
// trailing edge. It reaches back into the label's gap so the glyph sits close
// to the label. Doubled to beat the Tag's own button color.
const DismissButton = styled(Button)`
  margin-left: -${p => p.theme.space.xs};
  border-radius: ${p => p.theme.radius.xs};

  && {
    color: ${p => p.theme.tokens.content.secondary};
  }

  &&:hover,
  &&:active {
    color: ${p => p.theme.tokens.content.primary};
    background: none;
  }

  /* Inset, since the pill's label clips anything outside it. */
  &&:focus-visible {
    outline: none;
    box-shadow: inset 0 0 0 2px ${p => p.theme.tokens.focus.default};
  }
`;
