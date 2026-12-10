import {Fragment} from 'react';
import {useMutation, useQueryClient} from '@tanstack/react-query';
import {z} from 'zod';

import {Button} from '@sentry/scraps/button';
import {defaultFormOptions, useScrapsForm} from '@sentry/scraps/form';
import {Flex, Stack} from '@sentry/scraps/layout';
import type {ModalRenderProps} from '@sentry/scraps/modal';
import {openModal} from '@sentry/scraps/modal';
import {Heading, Text} from '@sentry/scraps/text';
import {toast} from '@sentry/scraps/toast';

import type {Project} from 'sentry/types/project';
import {RequestError} from 'sentry/utils/requestError/requestError';

import {
  addManualPauseMutationOptions,
  manualPausesQueryFilter,
} from 'admin/components/manualPauseQueries';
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

const schema = z.object({category: z.string()});

interface AddManualPauseModalProps extends ModalRenderProps {
  orgId: string;
  project?: Pick<Project, 'slug'>;
}

function AddManualPauseModal({
  Header,
  Body,
  Footer,
  closeModal,
  orgId,
  project,
}: AddManualPauseModalProps) {
  const queryClient = useQueryClient();
  const mutation = useMutation({
    ...addManualPauseMutationOptions({orgId, project}),
    onSuccess: () => {
      toast.success('Ingestion paused. The change can take a few minutes to apply.');
      queryClient.invalidateQueries(manualPausesQueryFilter(orgId));
      closeModal();
    },
    onError: error => {
      const detail = error instanceof RequestError ? error.responseJSON?.detail : null;
      toast.error(typeof detail === 'string' ? detail : 'Failed to pause ingestion.');
    },
  });

  const defaultValues: z.input<typeof schema> = {category: ''};
  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues,
    validators: {
      onDynamic: project
        ? schema.extend({category: z.string().min(1, 'Select a data category')})
        : schema,
    },
    onSubmit: ({value}) => {
      const {category} = schema.parse(value);
      return mutation.mutateAsync(category).catch(() => {});
    },
  });

  return (
    <form.AppForm form={form}>
      <Header>
        <Heading as="h2">Add Pause</Heading>
      </Header>
      <Body>
        <Stack gap="xl">
          <Text>
            {project ? (
              <Fragment>
                Sentry will reject new data of one category for{' '}
                <Text bold>{project.slug}</Text>.
              </Fragment>
            ) : (
              <Fragment>
                Sentry will reject all new data for every data category of{' '}
                <Text bold>every project</Text> in <Text bold>{orgId}</Text>.
              </Fragment>
            )}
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
  props: Pick<AddManualPauseModalProps, 'orgId' | 'project'>
) {
  openModal(modalProps => <AddManualPauseModal {...modalProps} {...props} />);
}
