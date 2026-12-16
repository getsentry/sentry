import moment from 'moment-timezone';
import {z} from 'zod';

import {Button} from '@sentry/scraps/button';
import {defaultFormOptions, useScrapsForm} from '@sentry/scraps/form';
import {openModal, type ModalRenderProps} from '@sentry/scraps/modal/store';
import {Heading} from '@sentry/scraps/text';

interface ChangeContractEndDateModalProps extends ModalRenderProps {
  contractPeriodEnd: string;
  onAction: (data: Record<string, unknown>) => Promise<unknown>;
}

const schema = z.object({contractPeriodEnd: z.iso.date('Enter a valid end date')});

function ChangeContractEndDateModal({
  contractPeriodEnd,
  onAction,
  Header,
  Body,
  Footer,
  closeModal,
}: ChangeContractEndDateModalProps) {
  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues: {contractPeriodEnd},
    validators: {onDynamic: schema},
    onSubmit: ({value}) =>
      onAction(value)
        .then(() => closeModal())
        .catch(() => {}),
  });

  return (
    <form.AppForm form={form}>
      <Header closeButton>
        <Heading as="h4">Update Contract End Date</Heading>
      </Header>
      <Body>
        <form.AppField name="contractPeriodEnd">
          {field => (
            <field.Layout.Stack
              label="End Date"
              hintText="The date at which this contract should end."
              required
            >
              <field.Input
                type="date"
                value={field.state.value}
                onChange={field.handleChange}
              />
            </field.Layout.Stack>
          )}
        </form.AppField>
      </Body>
      <Footer>
        <Button onClick={closeModal}>Cancel</Button>
        <form.SubmitButton>Submit</form.SubmitButton>
      </Footer>
    </form.AppForm>
  );
}

type Options = Omit<ChangeContractEndDateModalProps, keyof ModalRenderProps>;

const openActionModal = (props: Options) =>
  openModal(deps => <ChangeContractEndDateModal {...deps} {...props} />);

export function ChangeContractEndDateAction(props: Options) {
  return (
    <Button variant="link" size="zero" onClick={() => openActionModal(props)}>
      {moment(props.contractPeriodEnd).format('ll')}
    </Button>
  );
}
