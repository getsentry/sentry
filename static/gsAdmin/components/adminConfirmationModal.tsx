import {
  Fragment,
  isValidElement,
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from 'react';
import {z} from 'zod';

import type {ConfirmMessageRenderProps, OpenConfirmOptions} from '@sentry/scraps/confirm';
import {Confirm, openConfirmModal} from '@sentry/scraps/confirm';
import {withFieldGroup} from '@sentry/scraps/form';
import {Container, Stack} from '@sentry/scraps/layout';
import type {ModalRenderProps} from '@sentry/scraps/modal';

import {InputField} from 'sentry/components/forms/fields/inputField';
import {TextareaField} from 'sentry/components/forms/fields/textareaField';

type ConfirmProps = React.ComponentProps<typeof Confirm>;

export type AdminConfirmParams = {
  /**
   * Additional properties may be set via the renderModalSpecificContent
   */
  [key: string]: any;
  notes?: string;
  ticketURL?: string;
};

export const adminAuditSchema = z.object({
  ticketURL: z.url('Invalid ticket URL').or(z.literal('')),
  notes: z.string(),
});

export const adminAuditDefaults: z.input<typeof adminAuditSchema> = {
  ticketURL: '',
  notes: '',
};

export function adminAuditParams({
  ticketURL,
  notes,
}: z.output<typeof adminAuditSchema>): AdminConfirmParams {
  return {...(notes && {notes}), ...(ticketURL && {ticketURL})};
}

const adminAuditFieldsProps: {showTicketURL?: boolean} = {};

export const AdminAuditFields = withFieldGroup({
  defaultValues: adminAuditDefaults,
  props: adminAuditFieldsProps,
  render: function AdminAuditFieldsRender({group, showTicketURL = true}) {
    return (
      <Stack gap="lg">
        {showTicketURL && (
          <group.AppField name="ticketURL">
            {field => (
              <field.Layout.Stack label="TicketURL">
                <field.Input
                  type="url"
                  value={field.state.value}
                  onChange={field.handleChange}
                />
              </field.Layout.Stack>
            )}
          </group.AppField>
        )}
        <group.AppField name="notes">
          {field => (
            <field.Layout.Stack label="Notes">
              <field.TextArea
                autosize
                value={field.state.value}
                onChange={field.handleChange}
              />
            </field.Layout.Stack>
          )}
        </group.AppField>
      </Stack>
    );
  },
});

export type AdminActionModalProps = ModalRenderProps & {
  onConfirm: (params: AdminConfirmParams) => Promise<unknown>;
};

export type AdminConfirmRenderProps = Omit<
  ConfirmMessageRenderProps,
  'setConfirmCallback'
> & {
  onConfirm: Props['onConfirm'];
  setConfirmCallback: (cb: (params: AdminConfirmParams) => void) => void;
};

type Props = Omit<ConfirmProps, 'onConfirm'> & {
  modalSpecificContent?: React.ReactNode;
  onConfirm?: (params: AdminConfirmParams) => void;
  renderModalSpecificContent?: (props: AdminConfirmRenderProps) => React.ReactNode;
  showAuditFields?: boolean;
  showTicketURL?: boolean;
};

/**
 * A variant of the Confirm component that also includes audit trail
 * information, including a `ticketURL` and `notes`
 */
export function AdminConfirmationModal({
  children,
  onConfirm,
  renderModalSpecificContent,
  modalSpecificContent,
  showAuditFields = true,
  showTicketURL = true,
  ...props
}: Props) {
  return (
    <Confirm
      {...props}
      renderMessage={renderProps => (
        <AdminConfirmMessage
          {...{
            onConfirm,
            renderModalSpecificContent,
            modalSpecificContent,
            showAuditFields,
            showTicketURL,
          }}
          initiallyDisabled={props.disableConfirmButton}
          {...renderProps}
        />
      )}
    >
      {children}
    </Confirm>
  );
}

type OpenAdminConfirmOptions = Omit<OpenConfirmOptions, 'onConfirm'> & {
  modalSpecificContent?: React.ReactNode;
  onConfirm?: (params: AdminConfirmParams) => void;
  renderModalSpecificContent?: (props: AdminConfirmRenderProps) => React.ReactNode;
  showAuditFields?: boolean;
  showTicketURL?: boolean;
};

export const openAdminConfirmModal = ({
  onConfirm,
  renderModalSpecificContent,
  modalSpecificContent,
  showAuditFields = true,
  showTicketURL = true,
  ...opts
}: OpenAdminConfirmOptions) =>
  openConfirmModal({
    renderMessage: renderProps => (
      <AdminConfirmMessage
        {...{
          onConfirm,
          renderModalSpecificContent,
          modalSpecificContent,
          showAuditFields,
          showTicketURL,
        }}
        initiallyDisabled={opts.disableConfirmButton}
        {...renderProps}
      />
    ),
    ...opts,
  });

type ConfirmMessageProps = ConfirmMessageRenderProps &
  Pick<
    Props,
    | 'renderModalSpecificContent'
    | 'modalSpecificContent'
    | 'showAuditFields'
    | 'showTicketURL'
    | 'onConfirm'
  > & {initiallyDisabled?: boolean};

function AdminConfirmMessage({
  renderModalSpecificContent,
  modalSpecificContent,
  showAuditFields,
  showTicketURL,
  confirm,
  close,
  disableConfirmButton,
  setConfirmCallback,
  onConfirm,
  initiallyDisabled = false,
}: ConfirmMessageProps) {
  const [invalidTicketURL, setInvalidTicketURL] = useState(false);
  const [contentDisabled, setContentDisabled] = useState(initiallyDisabled);

  // Layout effect so a click that blurs an invalid Ticket URL finds Confirm already disabled.
  useLayoutEffect(() => {
    disableConfirmButton(contentDisabled || invalidTicketURL);
  }, [disableConfirmButton, contentDisabled, invalidTicketURL]);

  // These values are only read when the user confirms, so they are kept in
  // refs to ensure the registered confirm handler always sees the latest
  // values without needing to re-render.
  const notesRef = useRef<string | null>(null);
  const ticketURLRef = useRef<string | null>(null);
  const confirmCallbackRef = useRef<((params: AdminConfirmParams) => void) | null>(null);

  const handleConfirm = useCallback(() => {
    const notes = notesRef.current;
    const ticketURL = ticketURLRef.current;
    const confirmCallback = confirmCallbackRef.current;

    const params = {...(notes && {notes}), ...(ticketURL && {ticketURL})};

    // If a new confirm callback has been registered chain to that. The
    // downstream callback may choose to trigger onConfirm.
    if (confirmCallback === null) {
      onConfirm?.(params);
    } else {
      confirmCallback(params);
    }
  }, [onConfirm]);

  useEffect(() => {
    setConfirmCallback?.(handleConfirm);
  }, [setConfirmCallback, handleConfirm]);

  const bodyTopHalf =
    renderModalSpecificContent === undefined ? (
      isValidElement(modalSpecificContent) ? (
        modalSpecificContent
      ) : (
        <p>
          <strong>{modalSpecificContent}</strong>
        </p>
      )
    ) : (
      // Consumers register their confirm callback during render (class
      // constructors), so it must live in a ref: setting state here would
      // update this component while rendering a child.
      // oxlint-disable-next-line react/refs
      renderModalSpecificContent({
        confirm,
        close,
        disableConfirmButton: setContentDisabled,
        // XXX(epurkhiser): This can bit a bit confusing. Since this component
        // is already augmenting the Confirm component, we're actually
        // accepting a different confirmCallback, which accepts the audit
        // parameters.
        setConfirmCallback: confirmCallback => {
          confirmCallbackRef.current = confirmCallback;
        },
        onConfirm,
      })
    );

  return (
    <Fragment>
      {bodyTopHalf}

      {showAuditFields && (
        <Container marginTop="xl">
          {showTicketURL && (
            <InputField
              data-test-id="url-field"
              name="ticket-url"
              type="url"
              label="TicketURL"
              inline={false}
              stacked
              flexibleControlStateSize
              onChange={(ticketURL: any) => {
                ticketURLRef.current = ticketURL;
              }}
              error={invalidTicketURL ? 'Invalid ticket URL' : undefined}
              onBlur={(_: any, e: any) => {
                const isInvalid = !e.target.checkValidity() && e.target.value !== '';
                setInvalidTicketURL(isInvalid);
              }}
            />
          )}
          <TextareaField
            data-test-id="notes-field"
            name="notes"
            label="Notes"
            inline={false}
            stacked
            autosize
            flexibleControlStateSize
            onChange={(notes: any) => {
              notesRef.current = notes;
            }}
          />
        </Container>
      )}
    </Fragment>
  );
}
