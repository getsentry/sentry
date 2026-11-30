import styled from '@emotion/styled';
import {usePress} from '@react-aria/interactions';

import {Tag} from '@sentry/scraps/badge';
import {Tooltip} from '@sentry/scraps/tooltip';

import {CrossedOutIcon} from 'sentry/components/seer/markdown/embeds/crossedOutIcon';
import {SEER_EMBED_ICONS} from 'sentry/components/seer/markdown/embeds/embedIcons';
import {t} from 'sentry/locale';
import {
  getSeerSelectionLabel,
  type SeerSelectionItemType,
  useSeerSelection,
} from 'sentry/views/seerExplorer/contexts/seerSelection';
import {hasStructuredPageContext} from 'sentry/views/seerExplorer/hooks/usePageContextCapture';
import {usePageRouteString} from 'sentry/views/seerExplorer/utils';

/**
 * Shows the table selection Seer receives with the page context, and turns it
 * on or off. Renders nothing while no rows are selected, or on pages whose page
 * context can't carry the selection.
 */
export function SeerSelectionToggle() {
  const {selection, isIncluded, setIncluded} = useSeerSelection();
  const route = usePageRouteString();

  if (!selection || !hasStructuredPageContext(route)) {
    return null;
  }

  const {label, countLabel} = getSeerSelectionLabel(selection);
  return (
    <SeerSelectionPill
      itemType={selection.itemType}
      label={label}
      countLabel={countLabel}
      isIncluded={isIncluded}
      onToggle={() => setIncluded(!isIncluded)}
    />
  );
}

interface SeerSelectionPillProps {
  isIncluded: boolean;
  itemType: SeerSelectionItemType;
  label: string;
  onToggle: () => void;
  /** The count a label like "All issues" leaves out, for the name and tooltip. */
  countLabel?: string;
}

export function SeerSelectionPill({
  countLabel,
  isIncluded,
  itemType,
  label,
  onToggle,
}: SeerSelectionPillProps) {
  const {pressProps} = usePress({onPress: onToggle});
  const Icon = SEER_EMBED_ICONS[itemType];

  return (
    <Tooltip
      skipWrapper
      title={
        countLabel
          ? isIncluded
            ? t('Seer sees %s. Click to leave them out.', countLabel)
            : t('Click to let Seer see %s.', countLabel)
          : isIncluded
            ? t('Seer sees your selection. Click to leave it out.')
            : t('Click to let Seer see your selection.')
      }
    >
      <TogglePill
        {...pressProps}
        role="button"
        tabIndex={0}
        aria-pressed={isIncluded}
        aria-label={t('Include %s in context', countLabel ?? label)}
        variant={isIncluded ? 'info' : 'muted'}
        icon={isIncluded ? <Icon /> : <CrossedOutIcon icon={Icon} />}
      >
        {label}
      </TogglePill>
    </Tooltip>
  );
}

// The tag is the toggle itself: a Scraps Tag has no button form, and wrapping it
// in a <button> would put the Tag's <div>s inside the button.
const TogglePill = styled(Tag)`
  height: 24px;
  cursor: pointer;
  user-select: none;

  &:focus-visible {
    ${p => p.theme.focusRing()};
  }
`;
