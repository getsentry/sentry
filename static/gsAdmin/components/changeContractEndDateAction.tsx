import moment from 'moment-timezone';
import {z} from 'zod';

import {Button} from '@sentry/scraps/button';
import {defaultFormOptions, useScrapsForm} from '@sentry/scraps/form';
import {Flex} from '@sentry/scraps/layout';
import {openModal, type ModalRenderProps} from '@sentry/scraps/modal';
import {Heading} from '@sentry/scraps/text';

interface ChangeContractEndDateModalProps extends ModalRenderProps {
  contractPeriodEnd: string;
  onAction: (data: Record<string, unknown>) => Promise<unknown>;
  /**
   * The current contract start date. When set, staff can also move the start date,
   * which only billing platform contracts support.
   */
  contractPeriodStart?: string;
}

const contractPeriodEndSchema = z.iso.date('Enter a valid end date');
const endDateSchema = z.object({
  contractPeriodStart: z.string(),
  contractPeriodEnd: contractPeriodEndSchema,
});
const datesSchema = z.object({
  contractPeriodStart: z.iso.date('Enter a valid start date'),
  contractPeriodEnd: contractPeriodEndSchema,
});

function ChangeContractEndDateModal({
  contractPeriodStart,
  contractPeriodEnd,
  onAction,
  Header,
  Body,
  Footer,
  closeModal,
}: ChangeContractEndDateModalProps) {
  const canChangeStart = contractPeriodStart !== undefined;
  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues: {contractPeriodStart: contractPeriodStart ?? '', contractPeriodEnd},
    validators: {onDynamic: canChangeStart ? datesSchema : endDateSchema},
    onSubmit: ({value}) =>
      // An unchanged start lets the backend keep the term's length, as legacy billing
      // does when only the end date changes.
      onAction(
        canChangeStart && value.contractPeriodStart !== contractPeriodStart
          ? value
          : {contractPeriodEnd: value.contractPeriodEnd}
      )
        .then(() => closeModal())
        .catch(() => {}),
  });

  return (
    <form.AppForm form={form}>
      <Header closeButton>
        <Heading as="h3">
          {canChangeStart ? 'Update Contract Dates' : 'Update Contract End Date'}
        </Heading>
      </Header>
      <Body>
        {canChangeStart && (
          <form.AppField name="contractPeriodStart">
            {field => (
              <field.Layout.Stack
                label="Start Date"
                hintText="The first day of this contract's term. Must be on or before today."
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
        )}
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
        <Flex gap="md" justify="end">
          <Button onClick={closeModal}>Cancel</Button>
          <form.SubmitButton>Submit</form.SubmitButton>
        </Flex>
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
