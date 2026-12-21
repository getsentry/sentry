import {isValidElement, useCallback, useState} from 'react';
import {z} from 'zod';

import type {ButtonProps} from '@sentry/scraps/button';
import {Button} from '@sentry/scraps/button';
import {defaultFormOptions, useScrapsForm} from '@sentry/scraps/form';
import {Container, Stack} from '@sentry/scraps/layout';
import type {ModalRenderProps} from '@sentry/scraps/modal';
import {openModal} from '@sentry/scraps/modal';
import {Text} from '@sentry/scraps/text';

import type {ActionItem} from 'admin/components/detailsPage';

export type AdminConfirmParams = {
  /**
   * Additional properties may be set via the renderModalSpecificContent
   */
  [key: string]: any;
  notes?: string;
  ticketURL?: string;
};

/**
 * An optional ticket URL. Empty is valid, anything else must be http or https.
 */
export const ticketUrlSchema = z.union([
  z.literal(''),
  z.url({protocol: /^https?$/, error: 'Invalid ticket URL'}),
]);

export const adminAuditSchema = z.object({ticketURL: ticketUrlSchema, notes: z.string()});

export const adminAuditDefaults: z.input<typeof adminAuditSchema> = {
  ticketURL: '',
  notes: '',
};

/**
 * Drops empty audit fields so they are not sent with the action.
 */
export function adminAuditParams({
  ticketURL,
  notes,
}: z.output<typeof adminAuditSchema>): AdminConfirmParams {
  return {...(notes && {notes}), ...(ticketURL && {ticketURL})};
}

/**
 * Props for an admin action modal that owns its form. The modal calls
 * `onConfirm` with its params and the audit params, then closes once it resolves.
 */
export type AdminActionModalProps = ModalRenderProps & {
  onConfirm: (params: AdminConfirmParams) => Promise<unknown>;
};

type AdminConfirmCallback = (params: AdminConfirmParams) => void;

export type AdminConfirmRenderProps = {
  onConfirm: AdminConfirmOptions['onConfirm'];
  /**
   * Registers a callback that receives the audit params on confirm and
   * decides whether to call onConfirm.
   */
  setConfirmCallback: (cb: AdminConfirmCallback) => void;
};

type AdminConfirmOptions = {
  confirmText?: React.ReactNode;
  header?: string;
  modalSpecificContent?: React.ReactNode;
  onConfirm?: (params: AdminConfirmParams) => void;
  renderModalSpecificContent?: (props: AdminConfirmRenderProps) => React.ReactNode;
  showAuditFields?: boolean;
  showTicketURL?: boolean;
  variant?: ButtonProps['variant'];
};

function AdminConfirmModal({
  Header,
  Body,
  Footer,
  closeModal,
  confirmText = 'Confirm',
  header,
  modalSpecificContent,
  onConfirm,
  renderModalSpecificContent,
  showAuditFields = true,
  showTicketURL = true,
  variant = 'primary',
}: ModalRenderProps & AdminConfirmOptions) {
  // Registered by content that decides whether to call onConfirm.
  const [actionConfirm, setActionConfirm] = useState<AdminConfirmCallback | null>(null);
  const registerActionConfirm = useCallback(
    (cb: AdminConfirmCallback) => setActionConfirm(() => cb),
    []
  );

  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues: adminAuditDefaults,
    validators: {onDynamic: adminAuditSchema},
    onSubmit: ({value}) => {
      const params = adminAuditParams(value);
      if (actionConfirm === null) {
        onConfirm?.(params);
      } else {
        actionConfirm(params);
      }
      closeModal();
    },
  });

  return (
    <form.AppForm form={form}>
      {header && <Header title={header} />}
      <Body>
        <Stack gap="xl">
          <Container>
            {renderModalSpecificContent === undefined ? (
              isValidElement(modalSpecificContent) ? (
                modalSpecificContent
              ) : (
                <Text as="p">{modalSpecificContent}</Text>
              )
            ) : (
              renderModalSpecificContent({
                onConfirm,
                setConfirmCallback: registerActionConfirm,
              })
            )}
          </Container>
          {showAuditFields && (
            <Stack gap="lg">
              {showTicketURL && (
                <form.AppField name="ticketURL">
                  {field => (
                    <field.Layout.Stack label="TicketURL">
                      <field.Input
                        type="url"
                        value={field.state.value}
                        onChange={field.handleChange}
                      />
                    </field.Layout.Stack>
                  )}
                </form.AppField>
              )}
              <form.AppField name="notes">
                {field => (
                  <field.Layout.Stack label="Notes">
                    <field.TextArea
                      autosize
                      value={field.state.value}
                      onChange={field.handleChange}
                    />
                  </field.Layout.Stack>
                )}
              </form.AppField>
            </Stack>
          )}
        </Stack>
      </Body>
      <Footer>
        <Button onClick={closeModal}>Cancel</Button>
        <form.SubmitButton variant={variant}>{confirmText}</form.SubmitButton>
      </Footer>
    </form.AppForm>
  );
}

/**
 * Opens a confirmation modal that also collects audit trail information: a
 * `ticketURL` and `notes`.
 */
export function openAdminConfirmModal(options: AdminConfirmOptions) {
  openModal(deps => <AdminConfirmModal {...deps} {...options} />);
}

/**
 * Builds a menu action that asks for confirmation before running `onConfirm`.
 * The modal's header and content default to the action's `name` and `help`.
 */
export function confirmAction(
  action: Omit<ActionItem, 'onAction'>,
  options: AdminConfirmOptions
): ActionItem {
  return {
    ...action,
    onAction: () =>
      openAdminConfirmModal({
        header: action.name,
        modalSpecificContent: action.help,
        ...options,
      }),
  };
}
