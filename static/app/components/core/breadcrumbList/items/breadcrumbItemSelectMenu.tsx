import {CompactSelect} from '@sentry/scraps/compactSelect';
import type {SelectKey} from '@sentry/scraps/compactSelect';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';

import type {BreadcrumbItemSelectProps} from './breadcrumbItemSelect';
import {BREADCRUMB_SELECT_TRIGGER_PROPS} from './breadcrumbItemSelectTrigger';

export interface BreadcrumbItemSelectMenuProps<
  Value extends SelectKey = string,
> extends Omit<BreadcrumbItemSelectProps<Value>, 'label' | 'leadingGraphic' | 'to'> {
  triggerLabel: string;
}

export function BreadcrumbItemSelectMenu<Value extends SelectKey = string>({
  triggerLabel,
  ...props
}: BreadcrumbItemSelectMenuProps<Value>) {
  return (
    <CompactSelect
      {...props}
      size="sm"
      trigger={triggerProps => (
        <OverlayTrigger.IconButton
          {...triggerProps}
          {...BREADCRUMB_SELECT_TRIGGER_PROPS}
          aria-label={triggerLabel}
        />
      )}
    />
  );
}
