import type * as React from 'react';
import {Fragment, useContext, useRef} from 'react';
import {useKeyboard} from '@react-aria/interactions';
import type {SubmenuTriggerAria} from '@react-aria/menu';
import {useMenuItem} from '@react-aria/menu';
import {mergeProps, mergeRefs} from '@react-aria/utils';
import type {TreeState} from '@react-stately/tree';
import type {Node} from '@react-types/shared';
import {IconCheckmark} from '@sentry/icons/checkmark';
import {IconChevron} from '@sentry/icons/chevron';

import {Checkbox} from '@sentry/scraps/checkbox';
import {Flex} from '@sentry/scraps/layout';
import type {LinkProps} from '@sentry/scraps/link';
import {useLinkBehavior} from '@sentry/scraps/link/linkBehaviorContext';
import {
  ListItem,
  type ListItemProps,
  type MenuItemTrailingAction,
} from '@sentry/scraps/menu';
import type {UseOverlayProps} from '@sentry/scraps/useOverlay';
import {
  isAfterFirstInSection,
  type VirtualRowProps,
} from '@sentry/scraps/useVirtualCollection';

import {DropdownMenuContext, DropdownMenuTreeStateContext} from './context';
import {getMenuItemSelection} from './utils';

/**
 * Data attributes `DropdownMenuSection` spaces its items by: every item of a
 * section gets `data-section-item`, and the first one also gets
 * `data-first-in-section`. Marking the first item, rather than relying on
 * `:first-child`, keeps the spacing right in a virtualized menu, where spacer
 * elements sit between the rows.
 */
function getSectionItemAttributes(
  node: Node<MenuItemProps>,
  state: TreeState<MenuItemProps>
) {
  const section =
    node.parentKey === null || node.parentKey === undefined
      ? null
      : state.collection.getItem(node.parentKey);
  if (section?.type !== 'section') {
    return {};
  }
  return {
    'data-section-item': true,
    'data-first-in-section': isAfterFirstInSection(node, section) ? undefined : true,
  };
}

export type DropdownMenuSearchOptions = {placeholder?: string};

export type DropdownMenuContentSizeOptions = {
  maxHeight?: string | number;
  maxWidth?: string | number;
};

export interface MenuItemProps extends ListItemProps {
  /**
   * Item key. Must be unique across the entire menu, including sub-menus.
   */
  key: string;
  /**
   * Sub-items that are nested inside this item. By default, sub-items are
   * rendered collectively as menu sections inside the current menu. If
   * `submenu` is set, then they will be rendered together in a sub-menu.
   */
  children?: MenuItemProps[];
  /**
   * Pass a class name to the menu item.
   */
  className?: string;
  /**
   * Whether to close the menu when this item is clicked. Overrides the list-level
   * `closeOnSelect` prop when set.
   */
  closeOnSelect?: boolean;
  /**
   * Destination if this menu item is an external link.
   */
  externalHref?: string;
  /**
   * Hide item from the dropdown menu. Note: this will also remove the item
   * from the selection manager.
   */
  hidden?: boolean;
  /** Shows a checkmark, or a checkbox in a multi-select menu. */
  isSelected?: boolean;
  /**
   * Menu item label. Should preferably be a string. If not, provide a `textValue` prop
   * to enable search & keyboard select.
   */
  label?: ListItemProps['label'];
  /**
   * Function to call when user selects/clicks/taps on the menu item. The
   * item's key is passed as an argument.
   */
  onAction?: () => void;
  /**
   * Ref to the item's root element. For a section, this is the element that
   * wraps its label and items.
   */
  ref?: React.Ref<HTMLLIElement>;
  /**
   * When the parent menu or submenu uses `selectionMode`, set this to `false`
   * to render an item like Reset as a plain action.
   */
  selectable?: boolean;
  /**
   * Renders this item as a trigger for a nested sub-menu (only works when
   * `children` is also defined). Pass `true` for the defaults, or an object to
   * customize the sub-menu: `title` is shown as its header, and `position`
   * overrides where it opens relative to this item (defaults to `right-start`).
   * `maxHeight` and `maxWidth` cap its size without forcing smaller
   * menus to fill those dimensions.
   */
  submenu?:
    | boolean
    | (DropdownMenuContentSizeOptions & {
        /** Overrides the parent menu's `closeOnSelect` for items in this submenu. */
        closeOnSelect?: boolean;
        emptyMessage?: React.ReactNode;
        position?: UseOverlayProps['position'];
        search?: DropdownMenuSearchOptions;
        /** Defaults to 'single' regardless of the parent menu's selection mode. */
        selectionMode?: 'single' | 'multiple';
        title?: string;
      });
  /**
   * A plain text version of the `label` prop if the label is not a string. Used for
   * filtering and keyboard select (quick-focusing on options by typing the first letter).
   */
  textValue?: string;
  /**
   * Destination if this menu item is a link.
   */
  to?: LinkProps['to'];
  /**
   * An icon-only button rendered beside, rather than inside, the focusable menu item.
   */
  trailingAction?: MenuItemTrailingAction;
}

interface DropdownMenuItemProps<T extends React.ElementType = 'li'> {
  /**
   * Whether to close the menu when an item has been clicked/selected
   */
  closeOnSelect: boolean | undefined;
  /**
   * Node representation (from @react-aria) of the item
   */
  node: Node<MenuItemProps>;
  id?: string;
  /**
   * Whether the item is in a virtualized menu. React Aria then sets
   * `aria-posinset` and `aria-setsize`, so assistive technology knows the
   * item's position in the full menu rather than among the mounted rows.
   */
  isVirtualized?: boolean;
  /**
   * Ref to the inner focusable menu item.
   */
  menuItemRef?: React.Ref<HTMLElement>;
  /**
   * Handler that is called when the menu should close after selecting an item
   */
  onClose?: () => void;
  ref?: React.ComponentPropsWithRef<NoInfer<T>>['ref'];
  /**
   * Tag name for item wrapper
   */
  renderAs?: T;
  /**
   * Measurement props from a virtualized list, applied to the item's root
   * element. The root is measured rather than a wrapper, since submenu
   * wrappers use `display: contents` and have no height of their own.
   */
  rowProps?: VirtualRowProps;
  /**
   * Props from `useSubmenuTrigger`, set when this item opens a submenu.
   */
  submenuTriggerProps?: SubmenuTriggerAria<MenuItemProps>['submenuTriggerProps'];
}

/**
 * A menu item with a label, optional details, leading and trailing elements.
 * Can also be used as a trigger button for a submenu. See:
 * https://react-spectrum.adobe.com/react-aria/useMenu.html
 */
export function DropdownMenuItem<T extends React.ElementType = 'li'>({
  node,
  closeOnSelect,
  onClose,
  renderAs,
  ref,
  menuItemRef,
  submenuTriggerProps,
  isVirtualized,
  rowProps,
  ...props
}: DropdownMenuItemProps<T>) {
  const innerWrapRef = useRef<HTMLElement | null>(null);
  const trailingActionRef = useRef<HTMLButtonElement>(null);
  const state = useContext(DropdownMenuTreeStateContext);
  const isMultiSelect = state.selectionManager.selectionMode === 'multiple';
  const isDisabled = state.disabledKeys.has(node.key);
  const isFocused = state.selectionManager.focusedKey === node.key;
  const {
    key,
    onAction,
    to,
    label,
    isSelected = false,
    leadingItems,
    selectable: _selectable,
    submenu,
    trailingItems,
    trailingAction,
    externalHref,
    closeOnSelect: itemCloseOnSelect,
    ref: itemRef,
    ...itemProps
  } = node.value ?? {};
  const isSubmenu = !!submenu;
  const {isSelectable, showIndicator} = getMenuItemSelection(node.value, isMultiSelect);
  const isCheckbox = isMultiSelect && isSelectable;
  const {size} = node.props;
  const {rootMenuState} = useContext(DropdownMenuContext);
  const isLink = to || externalHref;
  // The router link that Link styles. Rendering StyledInnerWrap `as` Link would
  // make Emotion serialize both components' styles on every hover.
  const {Component: RouterLink, behavior: linkBehavior} = useLinkBehavior({to: to ?? ''});
  // Let React Aria keep checkboxes open on click or Space and close them on Enter.
  const resolvedCloseOnSelect =
    itemCloseOnSelect ?? closeOnSelect ?? (isCheckbox ? undefined : true);

  const actionHandler = () => {
    if (isLink) {
      // Close the menu after the click event has bubbled to the link
      // Only needed on links that do not unmount the menu
      if (resolvedCloseOnSelect) {
        requestAnimationFrame(() => rootMenuState?.close());
      }
      onAction?.();
      return;
    }
    onAction?.();
  };

  // ArrowRight moves focus to the trailing action. Submenu triggers get their
  // arrow key handling from `useSubmenuTrigger`.
  const {keyboardProps} = useKeyboard({
    onKeyDown: e => {
      // The trailing action sits outside the focusable menu item. Move to it
      // only when focus is still on the item itself and the button can take focus.
      if (
        e.key === 'ArrowRight' &&
        document.activeElement === innerWrapRef.current &&
        trailingActionRef.current
      ) {
        trailingActionRef.current.focus();
        if (document.activeElement === trailingActionRef.current) {
          e.preventDefault();
          return;
        }
      }

      e.continuePropagation();
    },
  });

  // Manage interactive events & create aria attributes
  const {isOpen: _isSubmenuOpen, ...submenuTriggerAriaProps} = submenuTriggerProps ?? {};
  const {menuItemProps, labelProps, descriptionProps} = useMenuItem(
    {
      ...submenuTriggerAriaProps,
      key: node.key,
      onAction: actionHandler,
      onClose: () => {
        onClose?.();
        rootMenuState?.close();
      },
      closeOnSelect: isLink ? false : resolvedCloseOnSelect,
      isDisabled,
      isVirtualized,
    },
    state,
    innerWrapRef
  );

  const makeInnerWrapProps = () => {
    if (to) {
      return {as: RouterLink, ...linkBehavior()};
    }

    if (externalHref) {
      return {
        as: 'a' as const,
        href: externalHref,
        target: '_blank',
        rel: 'noreferrer noopener',
      };
    }

    return {
      as: 'div' as const,
      onClick: (e: React.MouseEvent<HTMLDivElement>) => {
        e.preventDefault();
        e.stopPropagation();
      },
    };
  };
  const mergedMenuItemContentProps: React.HTMLAttributes<HTMLElement> = mergeProps(
    props,
    // React Aria applies the menu's selection mode to actions and disabled submenu triggers.
    isSelectable
      ? {...menuItemProps, 'aria-checked': isSelected}
      : {...menuItemProps, role: 'menuitem', 'aria-checked': undefined},
    keyboardProps,
    makeInnerWrapProps(),
    // oxlint-disable-next-line react/refs
    {ref: mergeRefs(menuItemRef, innerWrapRef), 'data-test-id': key}
  );
  const {onPointerEnter, onPointerMove, onPointerLeave, ...menuItemContentProps} =
    mergedMenuItemContentProps;
  const itemLabel = node.rendered ?? label;

  // The details overlay is portaled out of the row but still bubbles React events
  // through it. Ignore those, as useHover does, so the row tracks only its own box.
  const isFromRow = (event: React.PointerEvent<HTMLElement>) =>
    event.target instanceof Node && event.currentTarget.contains(event.target);

  // The row, not the item, handles pointer and arrow key events, so they cover the
  // trailing action that sits beside the item.
  const rowEventProps = {
    onPointerEnter: (event: React.PointerEvent<HTMLElement>) => {
      if (isFromRow(event)) {
        onPointerEnter?.(event);
      }
    },
    onPointerMove: (event: React.PointerEvent<HTMLElement>) => {
      if (isFromRow(event)) {
        onPointerMove?.(event);
      }
    },
    onPointerLeave: (event: React.PointerEvent<HTMLElement>) => {
      if (isFromRow(event)) {
        onPointerLeave?.(event);
      }
    },
    onKeyDown: (event: React.KeyboardEvent<HTMLElement>) => {
      // ArrowLeft returns from the trailing action to its item.
      if (event.key === 'ArrowLeft' && event.target === trailingActionRef.current) {
        event.preventDefault();
        event.stopPropagation();
        innerWrapRef.current?.focus();
      }
    },
  };

  return (
    <ListItem
      ref={mergeRefs(ref, itemRef, rowProps?.ref)}
      data-index={rowProps?.['data-index']}
      {...getSectionItemAttributes(node, state)}
      as={renderAs}
      label={itemLabel}
      leadingItems={
        showIndicator
          ? itemState => (
              <Fragment>
                {isCheckbox ? (
                  <Flex aria-hidden inert pointerEvents="none">
                    <Checkbox
                      size={size === 'xs' ? 'xs' : 'sm'}
                      checked={isSelected}
                      disabled={isDisabled}
                      readOnly
                      tabIndex={-1}
                    />
                  </Flex>
                ) : (
                  <IconCheckmark
                    size="md"
                    variant="accent"
                    aria-hidden
                    visibility={isSelected ? 'visible' : 'hidden'}
                  />
                )}
                {typeof leadingItems === 'function'
                  ? leadingItems(itemState)
                  : leadingItems}
              </Fragment>
            )
          : leadingItems
      }
      disabled={isDisabled}
      isFocused={isFocused}
      isSelected={isSelected}
      innerWrapProps={menuItemContentProps}
      labelProps={labelProps}
      detailsProps={descriptionProps}
      trailingAction={trailingAction}
      trailingActionRef={trailingActionRef}
      trailingItems={
        isSubmenu ? (
          <Fragment>
            {trailingItems as React.ReactNode}
            <IconChevron size="md" direction="right" aria-hidden="true" />
          </Fragment>
        ) : (
          trailingItems
        )
      }
      size={size}
      {...rowEventProps}
      {...itemProps}
    />
  );
}
