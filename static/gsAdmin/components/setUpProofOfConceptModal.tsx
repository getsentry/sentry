import {useState} from 'react';
import upperFirst from 'lodash/upperFirst';
import {z} from 'zod';

import {Alert} from '@sentry/scraps/alert';
import {Button} from '@sentry/scraps/button';
import {defaultFormOptions, useScrapsForm} from '@sentry/scraps/form';
import {Flex, Stack} from '@sentry/scraps/layout';
import type {ModalRenderProps} from '@sentry/scraps/modal';
import {openModal} from '@sentry/scraps/modal';
import {Heading, Text} from '@sentry/scraps/text';
import {toast} from '@sentry/scraps/toast';

import type {Organization} from 'sentry/types/organization';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';

import type {AdminConfirmParams} from 'admin/components/adminConfirmationModal';
import {
  AdminAuditFields,
  adminAuditDefaults,
  adminAuditParams,
  adminAuditSchema,
} from 'admin/components/adminConfirmationModal';
import {
  getAdminProductTrialCategories,
  isProductTrialStartBlockedOnPlan,
} from 'admin/components/customers/customerOverview';
import type {Subscription} from 'getsentry/types';
import {getProductTrial, isTrial} from 'getsentry/utils/billing';
import {getPlanCategoryName} from 'getsentry/utils/dataCategory';

const schema = z
  .object({
    startEnterpriseTrial: z.boolean(),
    trialDays: z.number().int().min(1, 'A trial lasts at least 1 day').nullable(),
    productTrials: z.array(z.string()),
    enableRestrictedMembers: z.boolean(),
    audit: adminAuditSchema,
  })
  .refine(values => !values.startEnterpriseTrial || values.trialDays !== null, {
    message: 'Enter how many days the enterprise trial lasts',
    path: ['trialDays'],
  });

type FormValues = z.input<typeof schema>;

type ProductTrialOption = {apiName: string; name: string};

export type ProofOfConceptStep =
  | {data: Record<string, unknown>; kind: 'updateCustomer'; label: string}
  | {kind: 'enableRestrictedMembers'; label: string};

/**
 * The changes that setting up a proof of concept makes, in the order they run.
 */
export function getProofOfConceptSteps(
  subscription: Subscription,
  values: Omit<FormValues, 'audit'>,
  productTrialOptions: ProductTrialOption[]
): ProofOfConceptStep[] {
  // _admin cannot start most product trials on an enterprise plan, so they start
  // before the enterprise trial does.
  const steps: ProofOfConceptStep[] = productTrialOptions
    .filter(option => values.productTrials.includes(option.apiName))
    .map(option => ({
      kind: 'updateCustomer',
      label: `Start the ${option.name} product trial`,
      data: {[`startTrial${upperFirst(option.apiName)}`]: true},
    }));

  if (values.startEnterpriseTrial && values.trialDays !== null) {
    steps.push({
      kind: 'updateCustomer',
      label: isTrial(subscription)
        ? `Replace the running trial with a ${values.trialDays}-day enterprise trial`
        : `Start a ${values.trialDays}-day enterprise trial (includes SSO)`,
      data: {trialDays: values.trialDays, startEnterpriseTrial: true},
    });
  }

  if (values.enableRestrictedMembers) {
    steps.push({
      kind: 'enableRestrictedMembers',
      label: 'Enable every member restricted by the member limit',
    });
  }

  return steps;
}

type Outcome = {completed: string[]; failed: string};

interface SetUpProofOfConceptModalProps extends ModalRenderProps {
  canEnableRestrictedMembers: boolean;
  onSuccess: () => void;
  organization: Organization;
  subscription: Subscription;
}

function SetUpProofOfConceptModal({
  Header,
  Body,
  Footer,
  closeModal,
  canEnableRestrictedMembers,
  organization,
  subscription,
  onSuccess,
}: SetUpProofOfConceptModalProps) {
  const [outcome, setOutcome] = useState<Outcome | null>(null);

  const productTrialOptions = getAdminProductTrialCategories(subscription, organization)
    .filter(
      categoryInfo =>
        !isProductTrialStartBlockedOnPlan(subscription, categoryInfo.plural) &&
        !getProductTrial(subscription.productTrials ?? [], categoryInfo.plural)?.isStarted
    )
    .map(categoryInfo => ({
      apiName: categoryInfo.plural,
      name: getPlanCategoryName({
        plan: subscription.planDetails,
        category: categoryInfo.plural,
        title: true,
      }),
    }));

  const runStep = (step: ProofOfConceptStep, audit: AdminConfirmParams) =>
    step.kind === 'updateCustomer'
      ? fetchMutation({
          method: 'PUT',
          url: getApiUrl('/customers/$organizationIdOrSlug/', {
            path: {organizationIdOrSlug: organization.slug},
          }),
          data: {...step.data, ...audit},
        })
      : fetchMutation({
          method: 'POST',
          url: getApiUrl(
            '/_admin/customers/$organizationIdOrSlug/members/enable-restricted/',
            {path: {organizationIdOrSlug: organization.slug}}
          ),
          data: audit,
        });

  const defaultValues: FormValues = {
    startEnterpriseTrial: !subscription.isEnterpriseTrial,
    trialDays: 28,
    productTrials: [],
    enableRestrictedMembers: canEnableRestrictedMembers,
    audit: adminAuditDefaults,
  };

  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues,
    validators: {onDynamic: schema},
    onSubmit: async ({value}) => {
      const {audit, ...values} = schema.parse(value);
      const auditParams = adminAuditParams(audit);
      const completed: string[] = [];
      for (const step of getProofOfConceptSteps(
        subscription,
        values,
        productTrialOptions
      )) {
        try {
          // Each step depends on the ones before it, so they run one at a time.
          await runStep(step, auditParams);
        } catch {
          setOutcome({completed, failed: step.label});
          // Reload anyway, since the earlier steps already changed the account.
          onSuccess();
          return;
        }
        completed.push(step.label);
      }
      toast.success('Proof of concept is set up.');
      onSuccess();
      closeModal();
    },
  });

  return (
    <form.AppForm form={form}>
      <Header>
        <Heading as="h4">Set Up Proof of Concept</Heading>
      </Header>
      <Body>
        <Stack gap="xl">
          {outcome && (
            <Alert variant="danger">
              {`Stopped at: ${outcome.failed}. `}
              {outcome.completed.length > 0
                ? `Already done: ${outcome.completed.join('; ')}.`
                : 'Nothing was changed.'}
            </Alert>
          )}
          {!subscription.isEnterpriseTrial && (
            <form.AppField name="startEnterpriseTrial">
              {field => (
                <field.Layout.Row
                  label="Enterprise trial"
                  hintText="Includes SSO and capped event limits."
                >
                  <field.Switch
                    checked={field.state.value}
                    onChange={field.handleChange}
                  />
                </field.Layout.Row>
              )}
            </form.AppField>
          )}
          <form.Subscribe selector={state => state.values.startEnterpriseTrial}>
            {startEnterpriseTrial =>
              startEnterpriseTrial && (
                <form.AppField name="trialDays">
                  {field => (
                    <field.Layout.Stack label="Enterprise trial length (days)" required>
                      <field.Number
                        min={1}
                        value={field.state.value}
                        onChange={field.handleChange}
                      />
                    </field.Layout.Stack>
                  )}
                </form.AppField>
              )
            }
          </form.Subscribe>
          {productTrialOptions.length > 0 && (
            <form.AppField name="productTrials">
              {field => (
                <field.CheckboxGroup
                  value={field.state.value}
                  onChange={field.handleChange}
                >
                  {({Item}) => (
                    <field.Layout.Stack
                      label="Product trials"
                      hintText="Unlimited volume for the product while its trial runs."
                    >
                      {productTrialOptions.map(option => (
                        <Item key={option.apiName} value={option.apiName}>
                          {option.name}
                        </Item>
                      ))}
                    </field.Layout.Stack>
                  )}
                </field.CheckboxGroup>
              )}
            </form.AppField>
          )}
          {canEnableRestrictedMembers && (
            <form.AppField name="enableRestrictedMembers">
              {field => (
                <field.Layout.Row
                  label="Enable restricted members"
                  hintText="Members the plan's member limit disabled."
                >
                  <field.Switch
                    checked={field.state.value}
                    onChange={field.handleChange}
                  />
                </field.Layout.Row>
              )}
            </form.AppField>
          )}
          <form.Subscribe selector={state => state.values}>
            {values => {
              const steps = getProofOfConceptSteps(
                subscription,
                values,
                productTrialOptions
              );
              return (
                <Stack gap="sm" aria-label="Changes">
                  <Text bold>What will change</Text>
                  {steps.length === 0 ? (
                    <Text variant="muted">Nothing is selected.</Text>
                  ) : (
                    <ol>
                      {steps.map(step => (
                        <li key={step.label}>{step.label}</li>
                      ))}
                    </ol>
                  )}
                </Stack>
              );
            }}
          </form.Subscribe>
          <AdminAuditFields form={form} fields="audit" />
        </Stack>
      </Body>
      <Footer>
        <Flex gap="md" justify="end">
          <Button onClick={closeModal}>{outcome ? 'Close' : 'Cancel'}</Button>
          {/* After a partial failure the account has changed, so a retry starts from a
              reopened modal that reflects it. */}
          {!outcome && (
            <form.Subscribe selector={state => state.values}>
              {values => (
                <form.SubmitButton
                  disabled={
                    getProofOfConceptSteps(subscription, values, productTrialOptions)
                      .length === 0
                  }
                >
                  Set Up
                </form.SubmitButton>
              )}
            </form.Subscribe>
          )}
        </Flex>
      </Footer>
    </form.AppForm>
  );
}

export function openSetUpProofOfConceptModal({
  canEnableRestrictedMembers,
  organization,
  subscription,
  onSuccess,
}: {
  canEnableRestrictedMembers: boolean;
  onSuccess: () => void;
  organization: Organization;
  subscription: Subscription;
}) {
  openModal(modalProps => (
    <SetUpProofOfConceptModal
      {...modalProps}
      canEnableRestrictedMembers={canEnableRestrictedMembers}
      organization={organization}
      subscription={subscription}
      onSuccess={onSuccess}
    />
  ));
}
