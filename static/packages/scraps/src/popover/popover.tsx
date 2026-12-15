import type * as React from 'react';
import {useRef} from 'react';
import {useTheme} from '@emotion/react';
import {useDialog} from '@react-aria/dialog';
import {FocusScope} from '@react-aria/focus';

import {Stack} from '@sentry/scraps/layout';
import {ControlContext} from '@sentry/scraps/menu';
import {Overlay, PositionWrapper} from '@sentry/scraps/overlay';
import type {TriggerProps} from '@sentry/scraps/overlayTrigger';
import {Heading} from '@sentry/scraps/text';
import type {UseOverlayProps} from '@sentry/scraps/useOverlay';
import {useOverlay} from '@sentry/scraps/useOverlay';

/**
 * A popover is a dialog, so it needs a name: screen readers announce it when
 * focus moves in. Either render a visible `title` or pass an `aria-label`.
 */
type PopoverName =
  | {
      /**
       * Heading rendered at the top of the popover. Names the dialog through
       * `aria-labelledby`.
       */
      title: React.ReactNode;
      'aria-label'?: never;
    }
  | {
      /**
       * Names the dialog when it has no visible title.
       */
      'aria-label': string;
      title?: never;
    };

interface PopoverBaseProps extends Pick<
  UseOverlayProps,
  'isOpen' | 'defaultOpen' | 'onOpenChange' | 'offset'
> {
  /**
   * The popover's content. Pass a function to get `close`, e.g. for a button
   * that dismisses the popover.
   */
  children: React.ReactNode | ((props: {close: () => void}) => React.ReactNode);
  /**
   * Renders the button that toggles the popover. Return
   * `OverlayTrigger.Button` or `OverlayTrigger.IconButton` and spread `props`
   * onto it.
   *
   * ```tsx
   * trigger={props => <OverlayTrigger.Button {...props}>Details</OverlayTrigger.Button>}
   * ```
   */
  trigger: (props: TriggerProps, isOpen: boolean) => React.ReactNode;
  /**
   * Max width of the popover, in pixels.
   * @default 320
   */
  maxWidth?: number;
  /**
   * Where to place the popover relative to the trigger.
   * @default 'bottom'
   */
  position?: UseOverlayProps['position'];
}

export type PopoverProps = PopoverBaseProps & PopoverName;

/**
 * A click-to-open panel for content the user interacts with: links, buttons,
 * or more than a short sentence. Focus moves into the popover when it opens
 * and returns to the trigger when it closes. Use `Tooltip` for short plain
 * text that describes the trigger.
 */
export function Popover({
  trigger,
  children,
  title,
  'aria-label': ariaLabel,
  maxWidth = 320,
  position = 'bottom',
  offset,
  isOpen: isOpenProp,
  defaultOpen,
  onOpenChange,
}: PopoverProps) {
  const theme = useTheme();
  const {isOpen, state, triggerProps, overlayProps, arrowProps} = useOverlay({
    isOpen: isOpenProp,
    defaultOpen,
    onOpenChange,
    position,
    offset,
    shouldApplyMinWidth: false,
  });
  // The trigger's aria-controls points at this id, so it belongs on the dialog.
  const {id, ...positionProps} = overlayProps;

  return (
    <ControlContext value={{overlayIsOpen: isOpen, search: '', searchable: false}}>
      {trigger(triggerProps as TriggerProps, isOpen)}
      {isOpen && (
        <PositionWrapper zIndex={theme.zIndex.dropdown} {...positionProps}>
          <FocusScope restoreFocus>
            <PopoverDialog
              id={id}
              title={title}
              aria-label={ariaLabel}
              arrowProps={arrowProps}
              maxWidth={maxWidth}
            >
              {typeof children === 'function' ? children({close: state.close}) : children}
            </PopoverDialog>
          </FocusScope>
        </PositionWrapper>
      )}
    </ControlContext>
  );
}

interface PopoverDialogProps {
  arrowProps: ReturnType<typeof useOverlay>['arrowProps'];
  children: React.ReactNode;
  maxWidth: number;
  'aria-label'?: string;
  id?: string;
  title?: React.ReactNode;
}

/**
 * Mounted only while open: useDialog focuses the dialog on mount.
 */
function PopoverDialog({
  arrowProps,
  children,
  maxWidth,
  title,
  id,
  'aria-label': ariaLabel,
}: PopoverDialogProps) {
  const ref = useRef<HTMLDivElement>(null);
  const {dialogProps, titleProps} = useDialog({id, 'aria-label': ariaLabel}, ref);

  return (
    <Overlay arrowProps={arrowProps}>
      <Stack {...dialogProps} ref={ref} gap="md" padding="lg" maxWidth={`${maxWidth}px`}>
        {title ? (
          <Heading as="h2" size="md" {...titleProps}>
            {title}
          </Heading>
        ) : null}
        {children}
      </Stack>
    </Overlay>
  );
}
