import {css} from '@emotion/react';
import styled from '@emotion/styled';
import {useMutation, useQuery} from '@tanstack/react-query';

import sentryPattern from 'sentry-images/pattern/sentry-pattern.png';

import {Alert} from '@sentry/scraps/alert';
import {defaultFormOptions, useScrapsForm} from '@sentry/scraps/form';
import {Flex, Grid, Stack, Surface} from '@sentry/scraps/layout';
import {Heading, Text} from '@sentry/scraps/text';
import {toast} from '@sentry/scraps/toast';

import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {t} from 'sentry/locale';
import {ConfigStore} from 'sentry/stores/configStore';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {getRequestErrorUserMessage} from 'sentry/utils/requestError/getRequestErrorUserMessage';
import {renderOptionField} from 'sentry/views/admin/optionField';
import type {
  OptionDefinition,
  OptionKey,
  OptionResponse,
  OptionValue,
} from 'sentry/views/admin/options';
import {
  getOption,
  getOptionInitialValue,
  getOptionSchema,
  isOptionRequired,
  sections,
  toFieldName,
} from 'sentry/views/admin/options';

type InstallWizardProps = {onConfigured: () => void};

export type InstallWizardOptions = Record<string, OptionResponse>;

type WizardField = {
  definition: OptionDefinition;
  key: OptionKey;
  name: string;
  option: OptionResponse;
  required: boolean;
};

type WizardSection = {fields: WizardField[]; key: string; heading?: string};

function getWizardSections(options: InstallWizardOptions): WizardSection[] {
  const optionKeys = Object.keys(options);
  const missingKeys = Object.entries(options)
    .filter(([, option]) => !option.field.isSet)
    .map(([key]) => key);
  // On a fresh install the backend reports every required option as set, so
  // prompt for all of them to have the admin confirm the values.
  const shownKeys = new Set(missingKeys.length > 0 ? missingKeys : optionKeys);

  return sections
    .map(section => ({
      key: section.key,
      heading: section.heading,
      fields: section.options.flatMap(key => {
        const option = options[key];
        if (!option || !shownKeys.has(key) || option.field.disabled) {
          return [];
        }
        const definition = getOption(key);
        return [
          {
            definition,
            key,
            name: toFieldName(key),
            option,
            required: isOptionRequired(definition, option.field),
          },
        ];
      }),
    }))
    .filter(section => section.fields.length > 0);
}

function InstallWizardForm({
  options,
  onConfigured,
}: InstallWizardProps & {options: InstallWizardOptions}) {
  const wizardSections = getWizardSections(options);
  const fields = wizardSections.flatMap(section => section.fields);

  const defaultValues: Record<string, OptionValue | undefined> = Object.fromEntries(
    fields.map(({definition, name, option}) => [
      name,
      getOptionInitialValue(definition, option),
    ])
  );

  const mutation = useMutation({
    mutationFn: (data: Record<string, OptionValue>) =>
      fetchMutation({
        url: getApiUrl('/internal/options/'),
        method: 'PUT',
        data,
        options: {query: {query: 'is:required'}},
      }),
    onSuccess: onConfigured,
    onError: error => {
      toast.error(
        getRequestErrorUserMessage(error, t('Unable to save the configuration.'))
      );
    },
  });

  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues,
    onSubmit: ({value}) => {
      const data: Record<string, OptionValue> = {};
      for (const {key, name} of fields) {
        const optionValue = value[name];
        if (optionValue !== undefined) {
          data[key] = optionValue;
        }
      }

      return mutation.mutateAsync(data).catch(() => {});
    },
  });

  return (
    <form.AppForm form={form}>
      <Stack gap="xl">
        <Text as="p">
          {t('Complete setup by filling out the required configuration.')}
        </Text>

        <Stack>
          {wizardSections.map(section => (
            <form.FieldGroup key={section.key} title={section.heading}>
              {section.fields.map(wizardField => (
                <form.AppField
                  key={wizardField.name}
                  name={wizardField.name}
                  validators={{
                    onDynamic: getOptionSchema(
                      wizardField.definition,
                      wizardField.required
                    ),
                  }}
                >
                  {renderOptionField(wizardField)}
                </form.AppField>
              ))}
            </form.FieldGroup>
          ))}

          <Flex justify="end">
            <form.SubmitButton>{t('Continue')}</form.SubmitButton>
          </Flex>
        </Stack>
      </Stack>
    </form.AppForm>
  );
}

export default function InstallWizard({onConfigured}: InstallWizardProps) {
  const {
    data: options,
    isPending,
    isError,
  } = useQuery(
    apiOptions.as<InstallWizardOptions>()('/internal/options/', {
      query: {query: 'is:required'},
      staleTime: 0,
    })
  );

  if (isPending) {
    return <LoadingIndicator />;
  }

  if (isError) {
    return (
      <Alert.Container>
        <Alert variant="danger">
          {t(
            'We were unable to load the required configuration from the Sentry server. Please take a look at the service logs.'
          )}
        </Alert>
      </Alert.Container>
    );
  }

  const version = ConfigStore.get('version');
  return (
    <SentryDocumentTitle noSuffix title={t('Setup Sentry')}>
      <Flex justify="center" padding="2xl">
        <Pattern />
        <Surface
          variant="overlay"
          elevation="high"
          width="100%"
          maxWidth="1000px"
          padding="3xl 3xl xl"
          containerType="inline-size"
        >
          <Grid
            flow="column"
            gap="md"
            justify="between"
            align="baseline"
            paddingBottom="xl"
          >
            <Heading as="h1">{t('Welcome to Sentry')}</Heading>
            <Text size="xl" bold>
              {version.current}
            </Text>
          </Grid>
          <InstallWizardForm options={options} onConfigured={onConfigured} />
        </Surface>
      </Flex>
    </SentryDocumentTitle>
  );
}

const fixedStyle = css`
  position: fixed;
  top: 0;
  right: 0;
  bottom: 0;
  left: 0;
`;

const Pattern = styled('div')`
  z-index: -1;

  &::before {
    ${fixedStyle}
    content: '';
    background-image: linear-gradient(
      to right,
      ${p => p.theme.tokens.background.transparent.accent.muted} 0%,
      ${p => p.theme.tokens.background.accent.vibrant} 100%
    );
    background-repeat: repeat-y;
  }

  &::after {
    ${fixedStyle}
    content: '';
    background: url(${sentryPattern});
    background-size: 400px;
    opacity: 0.8;
  }
`;
