import {z} from 'zod';

import {Button} from '@sentry/scraps/button';
import {defaultFormOptions, useScrapsForm} from '@sentry/scraps/form';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Heading} from '@sentry/scraps/text';

import {DataCategory} from 'sentry/types/core';
import {toTitleCase} from 'sentry/utils/string/toTitleCase';

import type {AdminActionModalProps} from 'admin/components/adminConfirmationModal';
import {
  adminAuditDefaults,
  adminAuditParams,
  adminAuditSchema,
} from 'admin/components/adminConfirmationModal';
import type {BilledDataCategoryInfo, Subscription} from 'getsentry/types';
import {
  getPlanCategoryName,
  isByteCategory,
  isContinuousProfiling,
  isEmergeCategory,
} from 'getsentry/utils/dataCategory';

export function getFreeEventsKey(dataCategory: DataCategory) {
  return `addFree${toTitleCase(dataCategory, {allowInnerUpperCase: true})}`;
}

type Props = AdminActionModalProps & {
  billedCategoryInfo: BilledDataCategoryInfo | null;
  dataCategory: DataCategory;
  displayName: string;
  subscription: Subscription;
};

const schema = adminAuditSchema.extend({
  freeEvents: z
    .number({error: 'Enter a number greater than zero'})
    .positive('Enter a number greater than zero'),
});

const defaultValues: typeof adminAuditDefaults & {freeEvents: number | null} = {
  freeEvents: null,
  ...adminAuditDefaults,
};

function parseFreeEvents(value: string) {
  const intValue = parseInt(value, 10);
  return isNaN(intValue) || intValue < 0 ? null : intValue;
}

function formatThousands(value: number) {
  return value.toString().replace(/\B(?=(\d{3})+(?!\d))/g, ',');
}

/**
 * Modal for gifting free events in a data category
 */
export function AddGiftEventsAction({
  Header,
  Body,
  Footer,
  closeModal,
  onConfirm,
  billedCategoryInfo,
  dataCategory,
  displayName,
  subscription,
}: Props) {
  const multiplier = billedCategoryInfo?.freeEventsMultiple ?? 0;

  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues,
    validators: {onDynamic: schema},
    onSubmit: ({value}) =>
      onConfirm({
        [getFreeEventsKey(dataCategory)]: (value.freeEvents ?? 0) * multiplier,
        ...adminAuditParams(value),
      })
        .then(closeModal)
        .catch(() => {}),
  });

  const categoryName = getPlanCategoryName({
    plan: subscription.planDetails,
    category: dataCategory,
    capitalize: false,
  });

  function getLabel() {
    if (isByteCategory(dataCategory)) {
      return `How many ${categoryName} in GB?`;
    }
    if (isContinuousProfiling(dataCategory)) {
      return 'How many profile hours?';
    }
    if (isEmergeCategory(dataCategory)) {
      return `How many ${categoryName}?`;
    }

    const addToMessage =
      multiplier > 1 ? ` in multiples of ${formatThousands(multiplier)}s?` : '?';
    return `How many ${categoryName}${addToMessage} (50 is ${formatThousands(50 * multiplier)} ${categoryName})`;
  }

  function getHelp(freeEvents: number | null) {
    const total = ((freeEvents ?? 0) * multiplier).toLocaleString();

    let postFix = '';
    if (isContinuousProfiling(dataCategory)) {
      postFix = total === '1' ? ' hour' : ' hours';
    }
    if (isByteCategory(dataCategory)) {
      postFix = ' GB';
    }
    if (dataCategory === DataCategory.SIZE_ANALYSIS) {
      postFix = total === '1' ? ' build' : ' builds';
    }
    return `Total: ${total}${postFix}`;
  }

  return (
    <form.AppForm form={form}>
      <Header closeButton>
        <Heading as="h4">Gift {displayName}</Heading>
      </Header>
      <Body>
        <Stack gap="xl">
          <form.AppField name="freeEvents">
            {field => (
              <field.Layout.Stack
                label={getLabel()}
                hintText={getHelp(field.state.value)}
              >
                <field.Input
                  autoFocus
                  data-test-id={`num-free-${dataCategory}`}
                  inputMode="numeric"
                  pattern="[0-9]*"
                  value={field.state.value === null ? '' : String(field.state.value)}
                  onChange={value => field.handleChange(parseFreeEvents(value))}
                />
              </field.Layout.Stack>
            )}
          </form.AppField>
          <Stack gap="lg">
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
        </Stack>
      </Body>
      <Footer>
        <Flex align="center" gap="xl">
          <Button onClick={closeModal}>Cancel</Button>
          <form.SubmitButton>Confirm</form.SubmitButton>
        </Flex>
      </Footer>
    </form.AppForm>
  );
}
