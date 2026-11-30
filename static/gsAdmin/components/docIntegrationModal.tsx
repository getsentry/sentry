import {Fragment} from 'react';
import {IconAdd} from '@sentry/icons/add';
import {IconDelete} from '@sentry/icons/delete';
import {useMutation, useQuery} from '@tanstack/react-query';
import {z} from 'zod';

import {Button} from '@sentry/scraps/button';
import {defaultFormOptions, setFieldErrors, useScrapsForm} from '@sentry/scraps/form';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import type {ModalRenderProps} from '@sentry/scraps/modal';
import {Spinner} from '@sentry/scraps/spinner';
import {Heading} from '@sentry/scraps/text';
import {toast} from '@sentry/scraps/toast';

import {AvatarChooser} from 'sentry/components/avatarChooser';
import {LoadingError} from 'sentry/components/loadingError';
import type {DocIntegration, IntegrationFeature} from 'sentry/types/integrations';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {getRequestErrorUserMessage} from 'sentry/utils/requestError/getRequestErrorUserMessage';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {requestErrorToFieldErrors} from 'sentry/utils/requestError/requestErrorToFieldErrors';
import {useNavigate} from 'sentry/utils/useNavigate';

const schema = z.object({
  name: z.string().trim().min(5, 'Name must be at least 5 characters'),
  author: z.string().trim().min(1, 'Author is required'),
  description: z.string().trim().min(1, 'Description is required'),
  url: z.url({protocol: /^https?$/, error: 'Enter a valid URL'}),
  resources: z.array(
    z.object({
      title: z.string().trim().min(1, 'Resource title is required'),
      url: z.url({protocol: /^https?$/, error: 'Enter a valid resource URL'}),
    })
  ),
  popularity: z
    .number()
    .int('Popularity must be a whole number')
    .min(0, 'Popularity must be at least 0')
    .max(32767, 'Popularity must be at most 32767')
    .nullable()
    .refine(value => value !== null, 'Popularity is required'),
  features: z.array(z.number()).min(1, 'Select at least one feature'),
});

type DocIntegrationPayload = Pick<
  DocIntegration,
  'name' | 'author' | 'description' | 'url' | 'popularity'
> & {features: number[]; resources: Array<{title: string; url: string}>};

const EMPTY_RESOURCE = {title: '', url: ''};

type Props = ModalRenderProps & {
  docIntegration?: DocIntegration;
  onSubmit?: (docIntegration: DocIntegration) => void;
};

export function DocIntegrationModal(props: Props) {
  const {
    docIntegration,
    Body,
    Footer,
    Header,
    onSubmit: propsOnSubmit,
    closeModal,
  } = props;
  const navigate = useNavigate();

  const {
    data: features,
    isError,
    isPending,
    refetch,
  } = useQuery(
    apiOptions.as<IntegrationFeature[]>()('/integration-features/', {staleTime: 0})
  );

  const mutation = useMutation({
    mutationFn: (data: DocIntegrationPayload) =>
      fetchMutation<DocIntegration>({
        url: docIntegration
          ? getApiUrl('/doc-integrations/$docIntegrationIdOrSlug/', {
              path: {docIntegrationIdOrSlug: docIntegration.slug},
            })
          : getApiUrl('/doc-integrations/'),
        method: docIntegration ? 'PUT' : 'POST',
        // PUT is not partial: an omitted is_draft defaults to true and unpublishes.
        data: docIntegration ? {...data, is_draft: docIntegration.isDraft} : data,
      }),
    onSuccess: newDocIntegration => {
      propsOnSubmit?.(newDocIntegration);
      if (docIntegration) {
        closeModal();
      } else {
        navigate(`/_admin/doc-integrations/${newDocIntegration.slug}/`);
      }
    },
    onError: error => {
      if (
        error instanceof RequestError &&
        setFieldErrors(form, requestErrorToFieldErrors(error, form.state.values))
      ) {
        return;
      }
      toast.error(getRequestErrorUserMessage(error, 'Unknown error while saving'));
    },
  });

  const defaultValues: z.input<typeof schema> = {
    name: docIntegration?.name ?? '',
    author: docIntegration?.author ?? '',
    description: docIntegration?.description ?? '',
    url: docIntegration?.url ?? '',
    resources: docIntegration ? (docIntegration.resources ?? []) : [EMPTY_RESOURCE],
    popularity: docIntegration?.popularity ?? null,
    features: docIntegration?.features?.map(({featureId}) => featureId) ?? [],
  };

  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues,
    validators: {onDynamic: schema},
    onSubmit: ({value}) => mutation.mutateAsync(schema.parse(value)).catch(() => {}),
  });

  if (isPending) {
    return <Spinner />;
  }

  if (isError) {
    return <LoadingError onRetry={refetch} />;
  }

  const featureOptions = features.map(({featureId, featureGate}) => ({
    value: featureId,
    label: featureGate.replace(/(^integrations-)/, ''),
  }));

  return (
    <form.AppForm form={form}>
      <Header closeButton>
        <Heading as="h2">
          {docIntegration ? `Edit ${docIntegration.name}` : 'Add New Doc Integration'}
        </Heading>
      </Header>
      <Body>
        <Stack gap="xl">
          <form.AppField name="name">
            {field => (
              <field.Layout.Stack
                label="Name"
                hintText="The name of the document integration."
                required
              >
                <field.Input
                  value={field.state.value}
                  onChange={field.handleChange}
                  placeholder={docIntegration ? docIntegration.name : 'Meow meow'}
                />
              </field.Layout.Stack>
            )}
          </form.AppField>
          <form.AppField name="author">
            {field => (
              <field.Layout.Stack
                label="Author"
                hintText="Who maintains this integration?"
                required
              >
                <field.Input
                  value={field.state.value}
                  onChange={field.handleChange}
                  placeholder={docIntegration ? docIntegration.author : 'Hellboy'}
                />
              </field.Layout.Stack>
            )}
          </form.AppField>
          <form.AppField name="description">
            {field => (
              <field.Layout.Stack
                label="Description"
                hintText="What does this integration do?"
                required
              >
                <field.TextArea
                  value={field.state.value}
                  onChange={field.handleChange}
                  placeholder={
                    docIntegration
                      ? docIntegration.description
                      : 'A cool cool integration.'
                  }
                />
              </field.Layout.Stack>
            )}
          </form.AppField>
          <form.AppField name="url">
            {field => (
              <field.Layout.Stack
                label="URL"
                hintText="The link to the installation document."
                required
              >
                <field.Input
                  value={field.state.value}
                  onChange={field.handleChange}
                  placeholder={
                    docIntegration ? docIntegration.url : 'https://www.meow.com'
                  }
                />
              </field.Layout.Stack>
            )}
          </form.AppField>
          <form.AppField name="resources" mode="array">
            {resourcesField => (
              <Stack gap="0" align="start">
                {resourcesField.state.value.map((_, i) => (
                  <Container key={i} width="100%">
                    <form.FieldGroup
                      hasButtons
                      title={
                        <Fragment>
                          Resource link
                          <Button
                            variant="transparent"
                            icon={<IconDelete />}
                            size="zero"
                            onClick={() => resourcesField.removeValue(i)}
                            aria-label="Remove resource link"
                          />
                        </Fragment>
                      }
                    >
                      <form.AppField name={`resources[${i}].title`}>
                        {field => (
                          <field.Layout.Stack
                            label="Resource Title"
                            hintText="The title of the resource."
                            required
                          >
                            <field.Input
                              value={field.state.value}
                              onChange={field.handleChange}
                              placeholder="Report Issue"
                            />
                          </field.Layout.Stack>
                        )}
                      </form.AppField>
                      <form.AppField name={`resources[${i}].url`}>
                        {field => (
                          <field.Layout.Stack
                            label="Resource URL"
                            hintText="A link to the resource."
                            required
                          >
                            <field.Input
                              value={field.state.value}
                              onChange={field.handleChange}
                              placeholder="https://www.meow.com/report-issue/"
                            />
                          </field.Layout.Stack>
                        )}
                      </form.AppField>
                    </form.FieldGroup>
                  </Container>
                ))}
                <Button
                  variant="link"
                  onClick={() => resourcesField.pushValue(EMPTY_RESOURCE)}
                  icon={<IconAdd size="xs" />}
                >
                  Add a resource link (e.g. docs, source code, feedback forms)
                </Button>
              </Stack>
            )}
          </form.AppField>
          <form.AppField name="popularity">
            {field => (
              <field.Layout.Stack
                label="Popularity"
                hintText="Higher values will be more prominent on the integration directory."
                required
              >
                <field.Number
                  value={field.state.value}
                  onChange={field.handleChange}
                  min={0}
                  max={32767}
                  placeholder={docIntegration ? String(docIntegration.popularity) : '8'}
                />
              </field.Layout.Stack>
            )}
          </form.AppField>
          <form.AppField name="features">
            {field => (
              <field.Layout.Stack
                label="Features"
                hintText="What features does this integration have?"
                required
              >
                <field.Select
                  multiple
                  value={field.state.value}
                  onChange={field.handleChange}
                  options={featureOptions}
                />
              </field.Layout.Stack>
            )}
          </form.AppField>
          {docIntegration && (
            <AvatarChooser
              type="docIntegration"
              supportedTypes={['upload']}
              endpoint={`/doc-integrations/${docIntegration.slug}/avatar/`}
              model={docIntegration}
              onSave={() => {}}
              title="Logo"
              help="The company's logo"
            />
          )}
        </Stack>
      </Body>
      <Footer>
        <Flex gap="md" justify="end">
          <Button onClick={closeModal}>Cancel</Button>
          <form.SubmitButton>{docIntegration ? 'Update' : 'Create'}</form.SubmitButton>
        </Flex>
      </Footer>
    </form.AppForm>
  );
}
