import {useMutation} from '@tanstack/react-query';
import {z} from 'zod';

import {Button} from '@sentry/scraps/button';
import {defaultFormOptions, useScrapsForm} from '@sentry/scraps/form';
import {Flex, Stack} from '@sentry/scraps/layout';
import type {ModalRenderProps} from '@sentry/scraps/modal';
import {openModal} from '@sentry/scraps/modal';
import {Heading, Text} from '@sentry/scraps/text';
import {toast} from '@sentry/scraps/toast';

import type {Project} from 'sentry/types/project';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {RequestError} from 'sentry/utils/requestError/requestError';

import {getCategoryTitleFromApiName} from 'admin/utils';

// Keep in sync with PAUSABLE_CATEGORIES in getsentry/api/sentry_solutions/manual_pause_quotas.py.
const PAUSABLE_CATEGORIES = [
  'error',
  'transaction',
  'span',
  'attachment',
  'replay',
  'profile_duration',
  'profile_duration_ui',
  'log_byte',
  'trace_metric_byte',
];

const CATEGORY_OPTIONS: Array<{label: string; value: string}> = PAUSABLE_CATEGORIES.map(
  category => ({value: category, label: getCategoryTitleFromApiName(category)})
);

// Keep in sync with REASON_SUFFIXES in getsentry/api/sentry_solutions/manual_pause_quotas.py.
const NO_REASON_SUFFIX = 'none';
const REASON_SUFFIX_OPTIONS = [
  {value: NO_REASON_SUFFIX, label: 'None'},
  {value: 'growth_limits', label: 'Growth limits'},
  {value: 'cost_centers', label: 'Cost centers'},
] as const;

const schema = z.object({
  category: z.string(),
  reasonSuffix: z.enum([NO_REASON_SUFFIX, 'growth_limits', 'cost_centers']),
});

interface AddManualPauseModalProps extends ModalRenderProps {
  onSuccess: () => void;
  orgId: string;
  /**
   * Pauses one data category of this project. Without a project, the modal
   * pauses all data of the organization.
   */
  project?: Pick<Project, 'id' | 'slug'>;
}

function AddManualPauseModal({
  Header,
  Body,
  Footer,
  closeModal,
  orgId,
  project,
  onSuccess,
}: AddManualPauseModalProps) {
  const mutation = useMutation({
    mutationFn: ({category, reasonSuffix}: z.output<typeof schema>) =>
      fetchMutation({
        method: 'PUT',
        url: project
          ? getApiUrl(
              '/organizations/$organizationIdOrSlug/projects/$projectIdOrSlug/category-pauses/$category/',
              {
                path: {
                  organizationIdOrSlug: orgId,
                  projectIdOrSlug: project.slug,
                  category,
                },
              }
            )
          : getApiUrl('/organizations/$organizationIdOrSlug/pause/', {
              path: {organizationIdOrSlug: orgId},
            }),
        data: {reasonSuffix: reasonSuffix === NO_REASON_SUFFIX ? null : reasonSuffix},
      }),
    onSuccess: () => {
      toast.success('Ingestion paused. The change can take a few minutes to apply.');
      onSuccess();
      closeModal();
    },
    onError: error => {
      const detail = error instanceof RequestError ? error.responseJSON?.detail : null;
      toast.error(typeof detail === 'string' ? detail : 'Failed to pause ingestion.');
    },
  });

  const defaultValues: z.input<typeof schema> = {
    category: '',
    reasonSuffix: NO_REASON_SUFFIX,
  };
  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues,
    validators: {
      onDynamic: project
        ? schema.extend({category: z.string().min(1, 'Select a data category')})
        : schema,
    },
    onSubmit: ({value}) => mutation.mutateAsync(schema.parse(value)).catch(() => {}),
  });

  return (
    <form.AppForm form={form}>
      <Header>
        <Heading as="h2">
          {project ? 'Pause Data Category' : 'Pause All Projects'}
        </Heading>
      </Header>
      <Body>
        <Stack gap="xl">
          <Text>
            {project
              ? `Sentry will reject new data of the category for ${project.slug}.`
              : 'Sentry will reject new data for every project in the organization.'}
          </Text>
          {project && (
            <form.AppField name="category">
              {field => (
                <field.Layout.Stack label="Data Category" required>
                  <field.Select
                    value={field.state.value}
                    onChange={field.handleChange}
                    options={CATEGORY_OPTIONS}
                    placeholder="Choose a data category"
                    disabled={mutation.isPending}
                  />
                </field.Layout.Stack>
              )}
            </form.AppField>
          )}
          <form.AppField name="reasonSuffix">
            {field => (
              <field.Layout.Stack
                label="Reason Suffix"
                hintText="Added to the end of the reason that usage stats show for rejected data."
              >
                <field.Select
                  value={field.state.value}
                  onChange={field.handleChange}
                  options={REASON_SUFFIX_OPTIONS}
                  disabled={mutation.isPending}
                />
              </field.Layout.Stack>
            )}
          </form.AppField>
        </Stack>
      </Body>
      <Footer>
        <Flex gap="md" justify="end">
          <Button onClick={closeModal}>Cancel</Button>
          <form.SubmitButton variant="danger">Pause</form.SubmitButton>
        </Flex>
      </Footer>
    </form.AppForm>
  );
}

export function openAddManualPauseModal(
  props: Pick<AddManualPauseModalProps, 'onSuccess' | 'orgId' | 'project'>
) {
  openModal(modalProps => <AddManualPauseModal {...modalProps} {...props} />);
}
