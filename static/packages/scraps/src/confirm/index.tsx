import type * as React from 'react';
import {cloneElement, Fragment, isValidElement, useId, useRef, useState} from 'react';

import {Alert} from '@sentry/scraps/alert';
import type {ButtonProps} from '@sentry/scraps/button';
import {Button} from '@sentry/scraps/button';
import type {ModalOptions, ModalRenderProps} from '@sentry/scraps/modal';
import {openModal} from '@sentry/scraps/modal';
import {useTranslation} from '@sentry/scraps/translation/useTranslation';

export type ConfirmMessageRenderProps = {
  /**
   * Closes the modal, if `bypass` is true, will call `onConfirm` callback
   */
  close: (e: React.MouseEvent) => void;
  /**
   * Confirms the modal
   */
  confirm: () => void;
  /**
   * Set the disabled state of the confirm button
   */
  disableConfirmButton: (disable: boolean) => void;
  /**
   * When the modal is confirmed the function registered will be called.
   *
   * Useful if your rendered message contains some functionality that should be
   * triggered upon the modal being confirmed.
   *
   * This should be called in the components componentDidMount.
   */
  setConfirmCallback: (cb: () => void) => void;
};

type ConfirmButtonsRenderProps = {
  /**
   * Applications can call this function to manually close the modal.
   */
  closeModal: () => void;
  /**
   * The default onClick behavior, including closing the modal and triggering the
   * onConfirm / onCancel callbacks.
   */
  defaultOnClick: () => void;
};

type ChildrenRenderProps = {open: () => void};

export type OpenConfirmOptions = {
  /**
   * If true, will skip the confirmation modal and call `onConfirm` callback
   */
  bypass?: boolean;
  /**
   * Text to show in the cancel button
   */
  cancelText?: React.ReactNode;
  /**
   * Text to show in the confirmation button
   */
  confirmText?: React.ReactNode;
  /**
   * Disables the confirm button.
   *
   * XXX: Once the modal has been opened mutating this property will _not_
   * propagate into the modal.
   *
   * If you need the confirm buttons disabled state to be reactively
   * controlled, consider using the renderMessage prop, which receives a
   * `disableConfirmButton` function that you may use to control the state of it.
   */
  disableConfirmButton?: boolean;
  /**
   * Message to display to user when an error occurs. Only used if `onConfirmAsync` is
   * provided and the promise rejects.
   */
  errorMessage?: React.ReactNode;
  /** Returns the element to focus after closing the confirmation dialog. */
  getReturnFocus?: ModalOptions['getReturnFocus'];
  /**
   * By default, the Confirm button has autofocus.
   * However, if `isDangerous` is true, the Cancel button receives autofocus instead,
   * preventing users from accidental modification of dangerous settings.
   */
  isDangerous?: boolean;
  /**
   * Message to display to user when asking for confirmation
   */
  message?: React.ReactNode;
  /**
   * User cancels the modal
   */
  onCancel?: () => void;
  /**
   * User closes the modal
   */
  onClose?: () => void;
  /**
   * Callback when user confirms
   *
   * If you pass a promise, the modal will not close until it resolves.
   * To customize the error message in case of rejection, pass the `errorMessage` prop.
   */
  onConfirm?: () => void | Promise<void>;
  /**
   * Callback function when user is in the confirming state called when the
   * confirm modal is opened
   */
  onConfirming?: () => void;
  /**
   * Modal is rendered
   */
  onRender?: () => void;
  /**
   * Button priority
   */
  priority?: ButtonProps['variant'];
  /**
   * Custom function to render the cancel button
   */
  renderCancelButton?: (props: ConfirmButtonsRenderProps) => React.ReactNode;
  /**
   * Custom function to render the confirm button
   */
  renderConfirmButton?: (props: ConfirmButtonsRenderProps) => React.ReactNode;
  /**
   * Used to render a message instead of using the static `message` prop.
   */
  renderMessage?: (renderProps: ConfirmMessageRenderProps) => React.ReactNode;
  /**
   * Title of the modal. Renders as the modal `Title`, which names the dialog
   * for screen readers.
   */
  title?: string;
};

interface Props extends OpenConfirmOptions {
  /**
   * Render props to control rendering of the modal in its entirety
   */
  children?:
    | ((renderProps: ChildrenRenderProps) => React.ReactNode)
    | React.ReactElement<{disabled: boolean; onClick: (e: React.MouseEvent) => void}>;
  /**
   * Passed to `children` render function
   */
  disabled?: boolean;
  /**
   * Stop event propagation when opening the confirm modal
   */
  stopPropagation?: boolean;
}

/**
 * Opens a confirmation modal when called. The procedural version of the
 * `Confirm` component
 */
export const openConfirmModal = ({
  bypass,
  onConfirming,
  priority = 'primary',
  cancelText,
  confirmText,
  disableConfirmButton = false,
  onClose,
  getReturnFocus,
  ...rest
}: OpenConfirmOptions) => {
  if (bypass) {
    rest.onConfirm?.();
    return;
  }

  const modalProps = {...rest, priority, confirmText, cancelText, disableConfirmButton};

  onConfirming?.();
  openModal(renderProps => <ConfirmModal {...renderProps} {...modalProps} />, {
    onClose,
    getReturnFocus,
  });
};

/**
 * The confirm component is somewhat special in that you can wrap any
 * onClick-able element with this to trigger a interstitial confirmation modal.
 *
 * This is the declarative alternative to using openConfirmModal
 */
export function Confirm({
  disabled,
  children,
  stopPropagation = false,
  ...openConfirmOptions
}: Props) {
  const triggerModal = (e?: React.MouseEvent) => {
    if (stopPropagation) {
      e?.stopPropagation();
    }

    if (disabled) {
      return;
    }

    openConfirmModal(openConfirmOptions);
  };

  if (typeof children === 'function') {
    return children({open: triggerModal});
  }

  if (!isValidElement(children)) {
    return null;
  }

  return cloneElement(children, {disabled, onClick: triggerModal});
}

type ModalProps = ModalRenderProps &
  Pick<
    Props,
    | 'priority'
    | 'renderMessage'
    | 'renderConfirmButton'
    | 'renderCancelButton'
    | 'message'
    | 'confirmText'
    | 'cancelText'
    | 'title'
    | 'isDangerous'
    | 'onConfirm'
    | 'onCancel'
    | 'disableConfirmButton'
    | 'onRender'
    | 'errorMessage'
  >;

function ConfirmModal({
  Header,
  Body,
  Footer,
  priority,
  confirmText,
  cancelText,
  title,
  isDangerous,
  renderConfirmButton,
  renderCancelButton,
  disableConfirmButton,
  onCancel,
  onConfirm,
  renderMessage,
  message,
  errorMessage,
  descriptionId,
  closeModal,
}: ModalProps) {
  const {t} = useTranslation();
  const confirmCallbackRef = useRef<() => void>(() => {});
  const [shouldDisableConfirmButton, setShouldDisableConfirmButton] =
    useState(disableConfirmButton);
  const [isConfirming, setIsConfirming] = useState(false);
  const [isError, setIsError] = useState(false);

  const handleClose = () => {
    onCancel?.();
    setShouldDisableConfirmButton(disableConfirmButton ?? false);

    // always reset `confirming` when modal visibility changes
    setIsConfirming(false);
    closeModal();
  };

  const handleConfirm = async () => {
    if (isConfirming) {
      return;
    }

    setIsConfirming(true);

    if (onConfirm) {
      try {
        await onConfirm();
      } catch (error) {
        setIsError(true);
        return;
        // oxlint-disable-next-line react/todo
      } finally {
        setIsConfirming(false);
      }
    }

    confirmCallbackRef.current();
    closeModal();
  };

  // VoiceOver skips a dialog's description, but reads the focused button's. The
  // dialog keeps the description when the button we focus is not ours to describe.
  const buttonMessageId = useId();
  const focusesOwnButton = isDangerous
    ? !renderCancelButton
    : !renderConfirmButton && !disableConfirmButton;
  const messageId = focusesOwnButton ? buttonMessageId : descriptionId;
  const describesButton = focusesOwnButton && !renderMessage;

  // Custom button text names its own button. A busy button hides its contents, so
  // it needs a label to keep a name.
  const confirmLabel =
    confirmText === undefined || isConfirming ? t('Confirm') : undefined;
  const cancelLabel = cancelText === undefined ? t('Cancel') : undefined;

  const makeConfirmMessage = () => {
    if (typeof renderMessage === 'function') {
      return renderMessage({
        confirm: handleConfirm,
        close: handleClose,
        disableConfirmButton: (state: boolean) => setShouldDisableConfirmButton(state),
        setConfirmCallback: (confirmCallback: () => void) =>
          (confirmCallbackRef.current = confirmCallback),
      });
    }

    if (isValidElement(message)) {
      return <div id={messageId}>{message}</div>;
    }

    return (
      <p id={messageId} style={{wordWrap: 'break-word'}}>
        {message}
      </p>
    );
  };

  return (
    <Fragment>
      {title && <Header title={title} />}
      <Body>
        {isError && (
          <Alert.Container>
            <Alert variant="danger" showIcon={false}>
              {errorMessage ?? t('Something went wrong. Please try again.')}
            </Alert>
          </Alert.Container>
        )}
        {/* oxlint-disable-next-line react/refs */}
        {makeConfirmMessage()}
      </Body>
      <Footer>
        {renderCancelButton ? (
          renderCancelButton({closeModal, defaultOnClick: handleClose})
        ) : (
          <Button
            onClick={handleClose}
            autoFocus={!!isDangerous}
            aria-describedby={describesButton && isDangerous ? messageId : undefined}
            aria-label={typeof cancelText === 'string' ? cancelText : cancelLabel}
          >
            {cancelText ?? t('Cancel')}
          </Button>
        )}
        {renderConfirmButton ? (
          // oxlint-disable-next-line react/refs
          renderConfirmButton({closeModal, defaultOnClick: handleConfirm})
        ) : (
          <Button
            data-test-id="confirm-button"
            disabled={shouldDisableConfirmButton}
            busy={isConfirming}
            variant={priority}
            onClick={handleConfirm}
            autoFocus={!isDangerous}
            aria-describedby={describesButton && !isDangerous ? messageId : undefined}
            aria-label={typeof confirmText === 'string' ? confirmText : confirmLabel}
          >
            {confirmText ?? t('Confirm')}
          </Button>
        )}
      </Footer>
    </Fragment>
  );
}
