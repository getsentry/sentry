import {useMutation} from '@tanstack/react-query';
import {z} from 'zod';

import {defaultFormOptions, setFieldErrors, useScrapsForm} from '@sentry/scraps/form';
import {Stack} from '@sentry/scraps/layout';
import type {ModalRenderProps} from '@sentry/scraps/modal/store';
import {Heading} from '@sentry/scraps/text';
import {toast} from '@sentry/scraps/toast';

import {t} from 'sentry/locale';
import type {Organization} from 'sentry/types/organization';
import type {Project} from 'sentry/types/project';
import {trackAnalytics} from 'sentry/utils/analytics';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {requestErrorToFieldErrors} from 'sentry/utils/requestError/requestErrorToFieldErrors';
import {useFetchTempestCredentials} from 'sentry/views/settings/project/tempest/hooks/useFetchTempestCredentials';

interface Props extends ModalRenderProps {
  organization: Organization;
  origin: 'onboarding' | 'project-creation' | 'project-settings';
  project: Project;
}

const schema = z.object({
  clientId: z.string().min(1, t('Client ID is required')),
  clientSecret: z.string().min(1, t('Client Secret is required')),
});

type FormValues = z.infer<typeof schema>;

// oxlint-disable-next-line @sentry/no-default-exports-outside-routes -- Existing lazy import outside routes.
export default function AddCredentialsModal({
  closeModal,
  organization,
  origin,
  project,
  Header,
  Body,
  Footer,
}: Props) {
  const {invalidateCredentialsCache} = useFetchTempestCredentials(organization, project);

  const mutation = useMutation({
    mutationFn: (data: FormValues) =>
      fetchMutation({
        url: getApiUrl(
          '/projects/$organizationIdOrSlug/$projectIdOrSlug/tempest-credentials/',
          {path: {organizationIdOrSlug: organization.slug, projectIdOrSlug: project.slug}}
        ),
        method: 'POST',
        data,
      }),
  });

  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues: {clientId: '', clientSecret: ''},
    validators: {onDynamic: schema},
    onSubmit: ({value, formApi}) =>
      mutation
        .mutateAsync(value)
        .then(() => {
          toast.success(t('Credentials submitted successfully'));
          invalidateCredentialsCache();
          trackAnalytics('tempest.credentials.added', {
            organization,
            project_slug: project.slug,
            origin,
          });
          closeModal();
        })
        .catch(error => {
          if (error instanceof RequestError) {
            setFieldErrors(
              formApi,
              requestErrorToFieldErrors(error, formApi.state.values)
            );
          } else {
            toast.error(t('Unable to add credentials'));
          }
        }),
  });

  return (
    <form.AppForm form={form}>
      <Header closeButton>
        <Heading as="h4">{t('Add New Credentials')}</Heading>
      </Header>
      <Body>
        <Stack gap="xl">
          <form.AppField name="clientId">
            {field => (
              <field.Layout.Stack label={t('Client ID')} required>
                <field.Input value={field.state.value} onChange={field.handleChange} />
              </field.Layout.Stack>
            )}
          </form.AppField>
          <form.AppField name="clientSecret">
            {field => (
              <field.Layout.Stack label={t('Client Secret')} required>
                <field.Input value={field.state.value} onChange={field.handleChange} />
              </field.Layout.Stack>
            )}
          </form.AppField>
        </Stack>
      </Body>
      <Footer>
        <form.SubmitButton>{t('Add Credentials')}</form.SubmitButton>
      </Footer>
    </form.AppForm>
  );
}
