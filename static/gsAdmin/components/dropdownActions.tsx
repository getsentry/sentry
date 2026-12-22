import {IconNot} from '@sentry/icons/not';

import {CompactSelect, type SelectOption} from '@sentry/scraps/compactSelect';
import {Flex} from '@sentry/scraps/layout';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';

import type {
  AdminConfirmOptions,
  AdminConfirmParams,
} from 'admin/components/adminConfirmationModal';
import {openAdminConfirmModal} from 'admin/components/adminConfirmationModal';

type BaseActionItem = {
  key: string;
  /**
   * Name of the action
   */
  name: string;
  /**
   * Is the action disabled?
   */
  disabled?: boolean;
  /**
   * The reason that the action is disabled
   */
  disabledReason?: string;
  /**
   * Help text under the action
   */
  help?: string;
  /**
   * If set to false will hide the item from the menu
   */
  visible?: boolean;
};

export type ActionItem = BaseActionItem &
  (
    | {
        /**
         * Runs as soon as the action is selected
         */
        onAction: () => void;
        confirmModalOpts?: never;
        onConfirm?: never;
      }
    | {
        /**
         * Runs after the action is confirmed in the admin confirm modal, which
         * defaults to the action's name and help
         */
        onConfirm: (params: AdminConfirmParams) => void;
        /**
         * Overrides for the admin confirm modal
         */
        confirmModalOpts?: Omit<AdminConfirmOptions, 'onConfirm'>;
        onAction?: never;
      }
  );

type Props = {actions: ActionItem[]; label: string};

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

        if (action.onConfirm) {
          openAdminConfirmModal({
            header: action.name,
            modalSpecificContent: action.help,
            ...action.confirmModalOpts,
            onConfirm: action.onConfirm,
          });
        } else {
          action.onAction();
        }
      }}
      trigger={triggerProps => (
        <OverlayTrigger.Button {...triggerProps} data-test-id="detail-actions">
          {label}
        </OverlayTrigger.Button>
      )}
    />
  );
}
