import {IconClose} from '@sentry/icons/close';

import {Button} from '@sentry/scraps/button';
import {Tooltip} from '@sentry/scraps/tooltip';

import {SEER_AUTOFIX_STEP_ICONS} from 'sentry/components/seer/markdown/embeds/embedIcons';
import {t} from 'sentry/locale';
import {
  CONTEXT_CHIP_ICONS,
  getContextChipKey,
  getContextChipLabel,
  type ContextChip,
} from 'sentry/views/seerExplorer/contextChips';
import {hasStructuredPageContext} from 'sentry/views/seerExplorer/hooks/usePageContextCapture';
import {useSeerExplorerChatState} from 'sentry/views/seerExplorer/seerExplorerChatStateContext';
import {useSeerExplorerContext} from 'sentry/views/seerExplorer/useSeerExplorerContext';
import {usePageRouteString} from 'sentry/views/seerExplorer/utils';

import {ComposerPill} from './seerSelectionToggle';

/**
 * Shows what "Ask Seer" entry points attached to the next message, each with
 * a control to detach it. Renders nothing while none is attached, or on pages
 * whose page context can't carry the chips, like the table selection's tag.
 */
export function SeerContextChips({onRemove}: {onRemove?: () => void}) {
  const {contextChips} = useSeerExplorerChatState();
  const {removeContextChip} = useSeerExplorerContext();
  const route = usePageRouteString();

  if (!hasStructuredPageContext(route)) {
    return null;
  }

  return contextChips.map(chip => {
    const key = getContextChipKey(chip);
    return (
      <SeerContextChip
        key={key}
        chip={chip}
        onRemove={() => {
          removeContextChip(key);
          // The button goes away with the chip, so focus would otherwise be lost.
          onRemove?.();
        }}
      />
    );
  });
}

export function SeerContextChip({
  chip,
  onRemove,
}: {
  chip: ContextChip;
  onRemove: () => void;
}) {
  const Icon =
    chip.type === 'autofix-step'
      ? SEER_AUTOFIX_STEP_ICONS[chip.step]
      : CONTEXT_CHIP_ICONS[chip.type];
  const label = getContextChipLabel(chip);

  return (
    <Tooltip
      skipWrapper
      title={
        chip.title
          ? t('Seer sees "%s" with your next message.', chip.title)
          : t('Seer sees this with your next message.')
      }
    >
      <ComposerPill role="group" aria-label={label} variant="info" icon={<Icon />}>
        {label}
        <Button
          size="zero"
          variant="transparent"
          icon={<IconClose size="xs" />}
          aria-label={t('Remove %s from context', label)}
          onClick={onRemove}
        />
      </ComposerPill>
    </Tooltip>
  );
}
