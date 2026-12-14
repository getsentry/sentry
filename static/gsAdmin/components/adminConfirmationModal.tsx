import {isValidElement, useCallback, useState} from 'react';
import {z} from 'zod';

import type {ButtonProps} from '@sentry/scraps/button';
import {Button} from '@sentry/scraps/button';
import {defaultFormOptions, useScrapsForm, withFieldGroup} from '@sentry/scraps/form';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import type {ModalRenderProps} from '@sentry/scraps/modal';
import {openModal} from '@sentry/scraps/modal';
import {Text} from '@sentry/scraps/text';

export type AdminConfirmParams = {
  /**
   * Additional properties may be set via the renderModalSpecificContent
   */
  [key: string]: any;
  notes?: string;
  ticketURL?: string;
};

export const adminAuditSchema = z.object({
  ticketURL: z.union([z.literal(''), z.url('Invalid ticket URL')]),
  notes: z.string(),
});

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

const adminAuditFieldsProps: {showTicketURL?: boolean} = {};

/**
 * The ticket URL and notes fields. Add an `audit` field to the form values
 * with `adminAuditDefaults` and `adminAuditSchema`, then render
 * `<AdminAuditFields form={form} fields="audit" />`.
 */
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
  header?: React.ReactNode;
  modalSpecificContent?: React.ReactNode;
  onCancel?: () => void;
  onConfirm?: (params: AdminConfirmParams) => void;
  priority?: ButtonProps['variant'];
  renderModalSpecificContent?: (props: AdminConfirmRenderProps) => React.ReactNode;
  showAuditFields?: boolean;
  showTicketURL?: boolean;
};

const auditFormSchema = z.object({audit: adminAuditSchema});

function AdminConfirmModal({
  Header,
  Body,
  Footer,
  closeModal,
  confirmText = 'Confirm',
  header,
  modalSpecificContent,
  onCancel,
  onConfirm,
  priority = 'primary',
  renderModalSpecificContent,
  showAuditFields = true,
  showTicketURL = true,
}: ModalRenderProps & AdminConfirmOptions) {
  // Registered by content that decides whether to call onConfirm.
  const [actionConfirm, setActionConfirm] = useState<AdminConfirmCallback | null>(null);
  const registerActionConfirm = useCallback(
    (cb: AdminConfirmCallback) => setActionConfirm(() => cb),
    []
  );

  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues: {audit: adminAuditDefaults},
    validators: {onDynamic: auditFormSchema},
    onSubmit: ({value}) => {
      const params = adminAuditParams(value.audit);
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
      {header && <Header>{header}</Header>}
      <Body>
        <Stack gap="xl">
          <Container>
            {renderModalSpecificContent === undefined ? (
              isValidElement(modalSpecificContent) ? (
                modalSpecificContent
              ) : (
                <Text as="p" bold>
                  {modalSpecificContent}
                </Text>
              )
            ) : (
              renderModalSpecificContent({
                onConfirm,
                setConfirmCallback: registerActionConfirm,
              })
            )}
          </Container>
          {showAuditFields && (
            <AdminAuditFields form={form} fields="audit" showTicketURL={showTicketURL} />
          )}
        </Stack>
      </Body>
      <Footer>
        <Flex align="center" gap="xl">
          <Button
            onClick={() => {
              onCancel?.();
              closeModal();
            }}
          >
            Cancel
          </Button>
          <form.SubmitButton variant={priority}>{confirmText}</form.SubmitButton>
        </Flex>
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
