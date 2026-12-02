import {css} from '@emotion/react';
import styled from '@emotion/styled';
import {useMutation, useQuery} from '@tanstack/react-query';

import sentryPattern from 'sentry-images/pattern/sentry-pattern.png';

import {Alert} from '@sentry/scraps/alert';
import {defaultFormOptions, useScrapsForm} from '@sentry/scraps/form';
import {Container, Flex, Grid, Stack} from '@sentry/scraps/layout';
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
import type {
  OptionDefinition,
  OptionResponse,
  OptionValue,
} from 'sentry/views/admin/options';
import {
  getOptionSchema,
  optionsForSection,
  sections,
  toFieldName,
} from 'sentry/views/admin/options';

type InstallWizardProps = {onConfigured: () => void};

export type InstallWizardOptions = Record<string, OptionResponse>;

type WizardField = {
  definition: OptionDefinition;
  name: string;
  option: OptionResponse;
  required: boolean;
};

type WizardSection = {fields: WizardField[]; key: string; heading?: string};

function WizardFieldLayout({
  label,
  hintText,
  children,
}: {
  children: React.ReactNode;
  label: React.ReactNode;
  hintText?: React.ReactNode;
}) {
  return (
    <Grid
      columns={{zero: 'minmax(0, 1fr)', md: 'repeat(2, minmax(0, 1fr))'}}
      gap="xl"
      align="center"
    >
      <Stack gap="xs" minWidth="0">
        {label}
        {hintText}
      </Stack>
      <Container minWidth="0">{children}</Container>
    </Grid>
  );
}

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
      fields: optionsForSection(section).flatMap(definition => {
        const option = options[definition.key];
        if (!option || !shownKeys.has(definition.key) || option.field.disabled) {
          return [];
        }
        const {required, allowEmpty} = option.field;
        const requireExplicitChoice =
          definition.type === 'radio' && !!definition.requireExplicitChoice;
        return [
          {
            definition,
            name: toFieldName(definition.key),
            option,
            required: (required && !allowEmpty) || requireExplicitChoice,
          },
        ];
      }),
    }))
    .filter(section => section.fields.length > 0);
}

function getInitialValue(
  definition: OptionDefinition,
  option: OptionResponse
): OptionValue | undefined {
  const storedValue =
    definition.type === 'radio' && definition.requireExplicitChoice
      ? undefined
      : option.value;
  const value = storedValue ?? definition.defaultValue?.();

  if (definition.type === 'boolean') {
    return Boolean(value);
  }
  if (
    typeof value === 'string' ||
    typeof value === 'number' ||
    typeof value === 'boolean'
  ) {
    return String(value);
  }
  return undefined;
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
      getInitialValue(definition, option),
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
  });

  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues,
    onSubmit: async ({value}) => {
      const data: Record<string, OptionValue> = {};
      for (const {definition, name} of fields) {
        const optionValue = value[name];
        if (optionValue !== undefined) {
          data[definition.key] = optionValue;
        }
      }

      try {
        await mutation.mutateAsync(data);
      } catch (error) {
        toast.error(
          getRequestErrorUserMessage(error, t('Unable to save the configuration.'))
        );
      }
    },
  });

  return (
    <form.AppForm form={form}>
      <Stack gap="xl" containerType="inline-size">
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
                  {field => {
                    const {definition, required} = wizardField;
                    const value = field.state.value;
                    let control: React.ReactNode;
                    switch (definition.type) {
                      case 'boolean':
                        control = (
                          <field.Switch
                            checked={value === true}
                            onChange={field.handleChange}
                          />
                        );
                        break;
                      case 'radio':
                        control = (
                          <field.RadioGroup
                            value={typeof value === 'string' ? value : ''}
                            onChange={field.handleChange}
                          >
                            {({Item}) => (
                              <Stack gap="sm">
                                {definition.choices.map(([choice, choiceLabel]) => (
                                  <Item key={choice} value={choice}>
                                    {choiceLabel}
                                  </Item>
                                ))}
                              </Stack>
                            )}
                          </field.RadioGroup>
                        );
                        break;
                      case 'text':
                      case 'email':
                      case 'url':
                        control = (
                          <field.Input
                            type={definition.type}
                            placeholder={definition.placeholder}
                            value={typeof value === 'string' ? value : ''}
                            onChange={field.handleChange}
                          />
                        );
                        break;
                    }

                    return (
                      <WizardFieldLayout
                        label={
                          <field.Meta.Label required={required}>
                            {definition.label}
                          </field.Meta.Label>
                        }
                        hintText={
                          definition.help ? (
                            <field.Meta.HintText>{definition.help}</field.Meta.HintText>
                          ) : undefined
                        }
                      >
                        {control}
                      </WizardFieldLayout>
                    );
                  }}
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
        <Container
          background="primary"
          radius="md"
          maxWidth="1000px"
          css={theme => css`
            box-shadow: ${theme.shadow.high};
            padding: 40px 40px 20px;
            z-index: ${theme.zIndex.initial};
          `}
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
        </Container>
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
