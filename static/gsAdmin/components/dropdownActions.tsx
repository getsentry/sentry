import {IconNot} from '@sentry/icons/not';

import {CompactSelect, type SelectOption} from '@sentry/scraps/compactSelect';
import {Flex} from '@sentry/scraps/layout';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';

type Props = {
  actions: Array<{
    key: string;
    name: string;
    onAction: () => void;
    disabled?: boolean;
    disabledReason?: string;
    help?: string;
    visible?: boolean;
  }>;
  label: string;
};

/**
 * Map actions to a format that can be used by the CompactSelect component. This exists
 * because this used a component with a different signature, and I
 */
function mapActionsToCompactSelect(
  actions: Props['actions']
): Array<SelectOption<string>> {
  return actions
    .map(action => {
      if (action.visible === false) {
        return null;
      }

      return {
        value: action.key,
        label: (
          <Flex as="span" align="center" gap="xs">
            {action.name}
            {action.disabled && <IconNot size="xs" variant="danger" />}
          </Flex>
        ),
        // This is required for compact select searching to work
        textValue: action.name,
        text: action.name,
        details: action.help,
        disabled: action.disabled,
        tooltip: action.disabled ? action.disabledReason : undefined,
        help: action.help,
      };
    })
    .filter(Boolean) as Array<SelectOption<string>>;
}

export function DropdownActions({actions, label}: Props) {
  return (
    <CompactSelect
      search
      options={mapActionsToCompactSelect(actions)}
      value={undefined}
      onChange={option => {
        const action = actions.find(a => a.key === option.value);
        if (!action || action.disabled) {
          return;
        }

        action.onAction();
      }}
      trigger={triggerProps => (
        <OverlayTrigger.Button {...triggerProps} data-test-id="detail-actions">
          {label}
        </OverlayTrigger.Button>
      )}
    />
  );
}
