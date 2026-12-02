import {IconOpen} from '@sentry/icons/open';
import {useMutation, useQuery} from '@tanstack/react-query';
import {z} from 'zod';

import {Button} from '@sentry/scraps/button';
import {defaultFormOptions, useScrapsForm} from '@sentry/scraps/form';
import {Flex, Stack} from '@sentry/scraps/layout';
import {ExternalLink, Link} from '@sentry/scraps/link';
import type {ModalRenderProps} from '@sentry/scraps/modal';
import {Heading, Text} from '@sentry/scraps/text';
import {toast} from '@sentry/scraps/toast';

import {List} from 'sentry/components/list';
import {ListItem} from 'sentry/components/list/listItem';
import {TextCopyInput} from 'sentry/components/textCopyInput';
import {t, tct} from 'sentry/locale';
import type {Integration} from 'sentry/types/integrations';
import type {Organization} from 'sentry/types/organization';
import type {Project} from 'sentry/types/project';
import {trackAnalytics} from 'sentry/utils/analytics';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {uniq} from 'sentry/utils/array/uniq';
import {fetchMutation} from 'sentry/utils/queryClient';
import {RequestError} from 'sentry/utils/requestError/requestError';

type DerivedCodeMapping = {
  filename: string;
  repo_branch: string;
  repo_name: string;
  source_path: string;
  stacktrace_root: string;
};

type RepoPathParsingResponse = {
  defaultBranch: string;
  integrationId: number;
  provider: string;
  repositoryId: number;
  sourceRoot: string;
  stackRoot: string;
};

const schema = z.object({sourceUrl: z.url(t('Enter a valid URL'))});

function firstMessage(value: unknown) {
  return Array.isArray(value) && typeof value[0] === 'string' ? value[0] : undefined;
}

interface StacktraceLinkModalProps extends ModalRenderProps {
  filename: string;
  integrations: Integration[];
  onSubmit: () => void;
  organization: Organization;
  project: Project;
  absPath?: string;
  module?: string;
  platform?: string;
}

export function StacktraceLinkModal({
  closeModal,
  onSubmit,
  organization,
  integrations,
  filename,
  absPath,
  module,
  platform,
  project,
  Header,
  Body,
  Footer,
}: StacktraceLinkModalProps) {
  const {data: suggestedCodeMappings} = useQuery({
    ...apiOptions.as<DerivedCodeMapping[] | null>()(
      '/organizations/$organizationIdOrSlug/derive-code-mappings/',
      {
        path: {organizationIdOrSlug: organization.slug},
        query: {
          projectId: project.id,
          stacktraceFilename: filename,
          module,
          absPath,
          platform,
        },
        staleTime: Infinity,
      }
    ),
    refetchOnWindowFocus: false,
    retry: false,
    notifyOnChangeProps: ['data'],
  });

  const sourceCodeProviders = integrations.filter(integration =>
    ['github', 'gitlab', 'bitbucket'].includes(integration.provider?.key)
  );

  // If they have more than one, they'll have to navigate themselves
  const hasOneSourceCodeIntegration = sourceCodeProviders.length === 1;
  const sourceCodeIntegration = hasOneSourceCodeIntegration
    ? sourceCodeProviders[0]
    : undefined;
  const sourceUrl = hasOneSourceCodeIntegration
    ? `https://${sourceCodeIntegration!.domainName}`
    : undefined;
  const providerDisplayName = sourceCodeIntegration?.provider.name;

  const suggestions = uniq(
    Array.isArray(suggestedCodeMappings)
      ? suggestedCodeMappings.map(suggestion => {
          if (hasOneSourceCodeIntegration) {
            const provider = sourceCodeProviders[0];
            if (provider?.provider?.key === 'bitbucket') {
              return `https://bitbucket.org/${suggestion.repo_name}/src/${suggestion.repo_branch}/${suggestion.filename}`;
            }
            if (provider?.provider?.key === 'gitlab') {
              return `https://gitlab.com/${suggestion.repo_name}/-/blob/${suggestion.repo_branch}/${suggestion.filename}`;
            }
          }
          return `https://github.com/${suggestion.repo_name}/blob/${suggestion.repo_branch}/${suggestion.filename}`;
        })
      : []
  ).slice(0, 2);

  const getPlaceholderUrl = () => {
    if (hasOneSourceCodeIntegration) {
      const provider = sourceCodeIntegration;
      if (provider?.provider?.key === 'bitbucket') {
        return 'https://bitbucket.org/workspace/repository/src/main/path/to/file';
      }
      if (provider?.provider?.key === 'gitlab') {
        return 'https://gitlab.com/group/project/-/blob/main/path/to/file';
      }
    }
    return 'https://github.com/organization/repository/blob/main/path/to/file';
  };

  const onManualSetup = () => {
    trackAnalytics('integrations.stacktrace_manual_option_clicked', {
      view: 'stacktrace_issue_details',
      setup_type: 'manual',
      provider:
        sourceCodeProviders.length === 1
          ? sourceCodeProviders[0]!.provider.name
          : 'unknown',
      organization,
    });
  };

  const mutation = useMutation({
    mutationFn: async (fileUrl: string) => {
      const configData = await fetchMutation<RepoPathParsingResponse>({
        url: getApiUrl(
          '/projects/$organizationIdOrSlug/$projectIdOrSlug/repo-path-parsing/',
          {path: {organizationIdOrSlug: organization.slug, projectIdOrSlug: project.slug}}
        ),
        method: 'POST',
        data: {sourceUrl: fileUrl, stackPath: filename, module, absPath, platform},
      });
      await fetchMutation({
        url: getApiUrl('/organizations/$organizationIdOrSlug/code-mappings/', {
          path: {organizationIdOrSlug: organization.slug},
        }),
        method: 'POST',
        data: {...configData, projectId: project.id},
      });
      return configData;
    },
    onError: error => {
      const errorJson = error instanceof RequestError ? error.responseJSON : undefined;
      const message =
        firstMessage(errorJson?.sourceUrl) ??
        firstMessage(errorJson?.nonFieldErrors) ??
        (typeof errorJson?.detail === 'string' ? errorJson.detail : undefined) ??
        t('Unable to save configuration');
      toast.error(
        message === 'Could not find repo'
          ? tct(
              'We can’t access this repository. [link:Add it] or use a URL from a connected repository.',
              {
                link: (
                  <Link
                    onClick={onManualSetup}
                    to={`/settings/${organization.slug}/repos/`}
                  />
                ),
              }
            )
          : message
      );
    },
    onSuccess: (configData, fileUrl) => {
      toast.success(t('Stack trace configuration saved.'));
      trackAnalytics('integrations.stacktrace_complete_setup', {
        setup_type: 'automatic',
        provider: configData.provider,
        view: 'stacktrace_issue_details',
        organization,
        is_suggestion: suggestions.includes(fileUrl),
      });
      closeModal();
      onSubmit();
    },
  });

  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues: {sourceUrl: ''},
    validators: {onDynamic: schema},
    onSubmit: ({value}) => {
      trackAnalytics('integrations.stacktrace_submit_config', {
        setup_type: 'automatic',
        view: 'stacktrace_issue_details',
        provider: sourceCodeProviders[0]?.provider.name ?? 'unknown',
        organization,
      });
      return mutation.mutateAsync(value.sourceUrl).catch(() => {});
    },
  });

  return (
    <form.AppForm form={form}>
      <Header closeButton>
        <Heading as="h4">{t('Set up Code Mapping')}</Heading>
      </Header>
      <Body>
        <Stack gap="xl">
          <Text as="p">
            {hasOneSourceCodeIntegration
              ? tct(
                  'We couldn’t find the source file automatically. Paste its [provider] URL so we can link to the source and identify suspect commits.',
                  {provider: providerDisplayName}
                )
              : t(
                  'We couldn’t find the source file automatically. Paste its URL so we can link to the source and identify suspect commits.'
                )}
          </Text>
          <List symbol="colored-numeric" gap="xl">
            <ListItem>
              <Stack gap="md">
                <Flex minHeight="24px" align="center">
                  <Text as="div">
                    {hasOneSourceCodeIntegration ? (
                      <ExternalLink href={sourceUrl}>
                        <Flex as="span" align="center" gap="xs">
                          {t(
                            'Open %s on %s',
                            sourceCodeIntegration!.name,
                            providerDisplayName
                          )}
                          <IconOpen size="xs" />
                        </Flex>
                      </ExternalLink>
                    ) : (
                      t('Open your source code provider')
                    )}
                  </Text>
                </Flex>
              </Stack>
            </ListItem>
            <ListItem>
              <Stack gap="md">
                <Flex minHeight="24px" align="center">
                  <Text as="div">{t('Find the repository containing this file')}</Text>
                </Flex>
                <TextCopyInput aria-label={t('File path')}>{filename}</TextCopyInput>
              </Stack>
            </ListItem>
            <ListItem>
              <Stack gap="md">
                <Flex minHeight="24px" align="center">
                  <Text as="div">
                    {suggestions.length
                      ? t('Copy a suggested URL or paste the file URL')
                      : t('Paste the file URL')}
                  </Text>
                </Flex>
                {suggestions.length ? (
                  <Stack gap="sm">
                    {suggestions.map(suggestion => (
                      <TextCopyInput key={suggestion} aria-label={t('Suggested URL')}>
                        {suggestion}
                      </TextCopyInput>
                    ))}
                  </Stack>
                ) : null}

                <form.AppField name="sourceUrl">
                  {field => (
                    <field.Input
                      aria-label={t('File URL')}
                      value={field.state.value}
                      onChange={field.handleChange}
                      placeholder={getPlaceholderUrl()}
                    />
                  )}
                </form.AppField>
              </Stack>
            </ListItem>
          </List>
        </Stack>
      </Body>
      <Footer>
        <Flex gap="md" justify="end">
          <Button onClick={closeModal}>{t('Cancel')}</Button>
          <form.SubmitButton>{t('Save mapping')}</form.SubmitButton>
        </Flex>
      </Footer>
    </form.AppForm>
  );
}
