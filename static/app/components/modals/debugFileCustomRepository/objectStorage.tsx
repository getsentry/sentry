import {z} from 'zod';

import {defaultFormOptions, useScrapsForm} from '@sentry/scraps/form';
import {Stack} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';
import type {ModalRenderProps} from '@sentry/scraps/modal';
import {Text} from '@sentry/scraps/text';

import {
  AWS_REGIONS,
  DEBUG_SOURCE_CASINGS,
  DEBUG_SOURCE_LAYOUTS,
  getDebugSourceName,
} from 'sentry/data/debugFileSources';
import {t, tct} from 'sentry/locale';
import type {
  CustomRepoAzure,
  CustomRepoFormData,
  CustomRepoGCS,
  CustomRepoS3,
} from 'sentry/types/debugFiles';
import {CustomRepoType} from 'sentry/types/debugFiles';
import {uniqueId} from 'sentry/utils/guid';

type S3SubmitData = Extract<CustomRepoFormData, {type: CustomRepoType.S3}>;
type GcsSubmitData = Extract<CustomRepoFormData, {type: CustomRepoType.GCS}>;
type AzureSubmitData = Extract<CustomRepoFormData, {type: CustomRepoType.AZURE}>;

const LAYOUT_OPTIONS = Object.entries(DEBUG_SOURCE_LAYOUTS).map(([value, label]) => ({
  value,
  label,
}));

const CASING_OPTIONS = Object.entries(DEBUG_SOURCE_CASINGS).map(([value, label]) => ({
  value,
  label,
}));

const REGION_OPTIONS: Array<{label: React.ReactNode; value: string}> = AWS_REGIONS.map(
  ([value, label]) => ({
    value,
    label: (
      <Text as="span" key={value}>
        <code>{value}</code> {label}
      </Text>
    ),
  })
);

type ModalProps = Pick<ModalRenderProps, 'Header' | 'Title' | 'Body' | 'Footer'>;

type S3Props = ModalProps & {
  onSubmit: (data: S3SubmitData) => Promise<void>;
  sourceConfig?: CustomRepoS3;
};

type GcsProps = ModalProps & {
  onSubmit: (data: GcsSubmitData) => Promise<void>;
  sourceConfig?: CustomRepoGCS;
};

type AzureProps = ModalProps & {
  onSubmit: (data: AzureSubmitData) => Promise<void>;
  sourceConfig?: CustomRepoAzure;
};

function RepositoryTitle({type, isEditing}: {isEditing: boolean; type: CustomRepoType}) {
  const name = getDebugSourceName(type);
  return isEditing
    ? tct('Update [name] Repository', {name})
    : tct('Add [name] Repository', {name});
}

export function S3Repository({
  Header,
  Title,
  Body,
  Footer,
  onSubmit,
  sourceConfig,
}: S3Props) {
  const {
    secret_key,
    layout,
    name,
    bucket,
    region,
    access_key,
    prefix,
    id,
    ...preservedConfig
  } = sourceConfig ?? {};

  // A stored secret is returned as `{'hidden-secret': true}`; when present the
  // field is optional (leaving it blank keeps the stored secret).
  const secretAlreadySet = typeof secret_key === 'object';

  const schema = z.object({
    id: z.string(),
    name: z.string().min(1, t('Name is required')),
    bucket: z.string().min(1, t('Bucket is required')),
    region: z
      .string()
      .nullable()
      .refine(value => value !== null, t('Region is required')),
    access_key: z.string().min(1, t('Access Key ID is required')),
    secret_key: secretAlreadySet
      ? z.string()
      : z.string().min(1, t('Secret Access Key is required')),
    prefix: z.string(),
    layoutType: z.string(),
    layoutCasing: z.string(),
  });

  const defaultValues: z.input<typeof schema> = {
    id: id ?? uniqueId(),
    name: name ?? '',
    bucket: bucket ?? '',
    region: region ?? null,
    access_key: access_key ?? '',
    secret_key: '',
    prefix: prefix ?? '',
    layoutType: layout?.type ?? 'native',
    layoutCasing: layout?.casing ?? 'default',
  };

  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues,
    validators: {onDynamic: schema},
    onSubmit: ({value}) => {
      const parsedValue = schema.parse(value);
      const data: S3SubmitData = {
        ...preservedConfig,
        id: parsedValue.id,
        name: parsedValue.name,
        bucket: parsedValue.bucket,
        region: parsedValue.region,
        access_key: parsedValue.access_key,
        type: CustomRepoType.S3,
        'layout.type': parsedValue.layoutType,
        'layout.casing': parsedValue.layoutCasing,
        prefix: parsedValue.prefix || undefined,
        ...(parsedValue.secret_key
          ? {secret_key: parsedValue.secret_key}
          : secretAlreadySet
            ? {secret_key: {'hidden-secret': true}}
            : {}),
      };
      return onSubmit(data);
    },
  });

  return (
    <form.AppForm form={form}>
      <Header closeButton>
        <Title>
          <RepositoryTitle type={CustomRepoType.S3} isEditing={!!sourceConfig} />
        </Title>
      </Header>
      <Body>
        <Stack gap="xl">
          <form.AppField name="name">
            {field => (
              <field.Layout.Stack
                label={t('Name')}
                hintText={t('A display name for this repository')}
                required
              >
                <field.Input
                  value={field.state.value}
                  onChange={field.handleChange}
                  placeholder={t('New Repository')}
                />
              </field.Layout.Stack>
            )}
          </form.AppField>
          <form.AppField name="bucket">
            {field => (
              <field.Layout.Stack
                label={t('Bucket')}
                hintText={t(
                  'Name of the S3 bucket. Read permissions are required to download symbols.'
                )}
                required
              >
                <field.Input
                  value={field.state.value}
                  onChange={field.handleChange}
                  placeholder="s3-bucket-name"
                />
              </field.Layout.Stack>
            )}
          </form.AppField>
          <form.AppField name="region">
            {field => (
              <field.Layout.Stack
                label={t('Region')}
                hintText={t('The AWS region and availability zone of the bucket.')}
                required
              >
                <field.Select
                  value={field.state.value}
                  onChange={field.handleChange}
                  options={REGION_OPTIONS}
                />
              </field.Layout.Stack>
            )}
          </form.AppField>
          <form.AppField name="access_key">
            {field => (
              <field.Layout.Stack
                label={t('Access Key ID')}
                hintText={tct(
                  'Access key to the AWS account. Credentials can be managed in the [link].',
                  {
                    link: (
                      <ExternalLink href="https://console.aws.amazon.com/iam/">
                        {t('IAM console')}
                      </ExternalLink>
                    ),
                  }
                )}
                required
              >
                <field.Input
                  value={field.state.value}
                  onChange={field.handleChange}
                  placeholder="AKIAIOSFODNN7EXAMPLE"
                />
              </field.Layout.Stack>
            )}
          </form.AppField>
          <form.AppField name="secret_key">
            {field => (
              <field.Layout.Stack
                label={t('Secret Access Key')}
                required={!secretAlreadySet}
              >
                <field.Input
                  value={field.state.value}
                  onChange={field.handleChange}
                  placeholder={
                    secretAlreadySet
                      ? t('(Secret Access Key unchanged)')
                      : 'wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY'
                  }
                />
              </field.Layout.Stack>
            )}
          </form.AppField>
          <form.AppField name="prefix">
            {field => (
              <field.Layout.Stack
                label={t('Root Path')}
                hintText={t(
                  'The path at which files are located within this repository.'
                )}
              >
                <field.Input
                  value={field.state.value}
                  onChange={field.handleChange}
                  placeholder="/"
                />
              </field.Layout.Stack>
            )}
          </form.AppField>
          <form.AppField name="layoutType">
            {field => (
              <field.Layout.Stack
                label={t('Directory Layout')}
                hintText={t('The layout of the folder structure.')}
              >
                <field.Select
                  value={field.state.value}
                  onChange={field.handleChange}
                  options={LAYOUT_OPTIONS}
                />
              </field.Layout.Stack>
            )}
          </form.AppField>
          <form.AppField name="layoutCasing">
            {field => (
              <field.Layout.Stack
                label={t('Path Casing')}
                hintText={t('The case of files and folders.')}
              >
                <field.Select
                  value={field.state.value}
                  onChange={field.handleChange}
                  options={CASING_OPTIONS}
                />
              </field.Layout.Stack>
            )}
          </form.AppField>
        </Stack>
      </Body>
      <Footer>
        <form.SubmitButton>{t('Save changes')}</form.SubmitButton>
      </Footer>
    </form.AppForm>
  );
}

export function GcsRepository({
  Header,
  Title,
  Body,
  Footer,
  onSubmit,
  sourceConfig,
}: GcsProps) {
  const {
    private_key,
    layout,
    name,
    bucket,
    client_email,
    prefix,
    id,
    ...preservedConfig
  } = sourceConfig ?? {};

  const privateKeyAlreadySet = typeof private_key === 'object';

  const schema = z.object({
    id: z.string(),
    name: z.string().min(1, t('Name is required')),
    bucket: z.string().min(1, t('Bucket is required')),
    client_email: z
      .string()
      .min(1, t('Client Email is required'))
      .pipe(z.email(t('Enter a valid email address'))),
    private_key: privateKeyAlreadySet
      ? z.string()
      : z.string().min(1, t('Private Key is required')),
    prefix: z.string(),
    layoutType: z.string(),
    layoutCasing: z.string(),
  });

  const defaultValues: z.input<typeof schema> = {
    id: id ?? uniqueId(),
    name: name ?? '',
    bucket: bucket ?? '',
    client_email: client_email ?? '',
    private_key: '',
    prefix: prefix ?? '',
    layoutType: layout?.type ?? 'native',
    layoutCasing: layout?.casing ?? 'default',
  };

  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues,
    validators: {onDynamic: schema},
    onSubmit: ({value}) => {
      const parsedValue = schema.parse(value);
      const data: GcsSubmitData = {
        ...preservedConfig,
        id: parsedValue.id,
        name: parsedValue.name,
        bucket: parsedValue.bucket,
        client_email: parsedValue.client_email,
        type: CustomRepoType.GCS,
        'layout.type': parsedValue.layoutType,
        'layout.casing': parsedValue.layoutCasing,
        prefix: parsedValue.prefix || undefined,
        ...(parsedValue.private_key
          ? {private_key: parsedValue.private_key}
          : privateKeyAlreadySet
            ? {private_key: {'hidden-secret': true}}
            : {}),
      };
      return onSubmit(data);
    },
  });

  return (
    <form.AppForm form={form}>
      <Header closeButton>
        <Title>
          <RepositoryTitle type={CustomRepoType.GCS} isEditing={!!sourceConfig} />
        </Title>
      </Header>
      <Body>
        <Stack gap="xl">
          <form.AppField name="name">
            {field => (
              <field.Layout.Stack
                label={t('Name')}
                hintText={t('A display name for this repository')}
                required
              >
                <field.Input
                  value={field.state.value}
                  onChange={field.handleChange}
                  placeholder={t('New Repository')}
                />
              </field.Layout.Stack>
            )}
          </form.AppField>
          <form.AppField name="bucket">
            {field => (
              <field.Layout.Stack
                label={t('Bucket')}
                hintText={t(
                  'Name of the GCS bucket. Read permissions are required to download symbols.'
                )}
                required
              >
                <field.Input
                  value={field.state.value}
                  onChange={field.handleChange}
                  placeholder="gcs-bucket-name"
                />
              </field.Layout.Stack>
            )}
          </form.AppField>
          <form.AppField name="client_email">
            {field => (
              <field.Layout.Stack
                label={t('Client Email')}
                hintText={t('Email address of the GCS service account.')}
                required
              >
                <field.Input
                  type="email"
                  value={field.state.value}
                  onChange={field.handleChange}
                  placeholder="user@project.iam.gserviceaccount.com"
                />
              </field.Layout.Stack>
            )}
          </form.AppField>
          <form.AppField name="private_key">
            {field => (
              <field.Layout.Stack
                label={t('Private Key')}
                required={!privateKeyAlreadySet}
              >
                <field.TextArea
                  autosize
                  rows={3}
                  maxRows={5}
                  value={field.state.value}
                  onChange={field.handleChange}
                  placeholder={
                    privateKeyAlreadySet
                      ? t('(Private Key unchanged)')
                      : '-----BEGIN PRIVATE KEY-----\n[PRIVATE-KEY]\n-----END PRIVATE KEY-----'
                  }
                />
                <Text size="sm" variant="muted">
                  {tct(
                    'The service account key. Credentials can be managed on the [link].',
                    {
                      link: (
                        <ExternalLink href="https://console.cloud.google.com/project/_/iam-admin">
                          IAM &amp; Admin Page
                        </ExternalLink>
                      ),
                    }
                  )}
                </Text>
              </field.Layout.Stack>
            )}
          </form.AppField>
          <form.AppField name="prefix">
            {field => (
              <field.Layout.Stack
                label={t('Root Path')}
                hintText={t(
                  'The path at which files are located within this repository.'
                )}
              >
                <field.Input
                  value={field.state.value}
                  onChange={field.handleChange}
                  placeholder="/"
                />
              </field.Layout.Stack>
            )}
          </form.AppField>
          <form.AppField name="layoutType">
            {field => (
              <field.Layout.Stack
                label={t('Directory Layout')}
                hintText={t('The layout of the folder structure.')}
              >
                <field.Select
                  value={field.state.value}
                  onChange={field.handleChange}
                  options={LAYOUT_OPTIONS}
                />
              </field.Layout.Stack>
            )}
          </form.AppField>
          <form.AppField name="layoutCasing">
            {field => (
              <field.Layout.Stack
                label={t('Path Casing')}
                hintText={t('The case of files and folders.')}
              >
                <field.Select
                  value={field.state.value}
                  onChange={field.handleChange}
                  options={CASING_OPTIONS}
                />
              </field.Layout.Stack>
            )}
          </form.AppField>
        </Stack>
      </Body>
      <Footer>
        <form.SubmitButton>{t('Save changes')}</form.SubmitButton>
      </Footer>
    </form.AppForm>
  );
}

export function AzureRepository({
  Header,
  Title,
  Body,
  Footer,
  onSubmit,
  sourceConfig,
}: AzureProps) {
  const {
    client_secret,
    layout,
    name,
    account,
    container,
    tenant_id,
    client_id,
    prefix,
    id,
    ...preservedConfig
  } = sourceConfig ?? {};

  const secretAlreadySet = typeof client_secret === 'object';

  const schema = z.object({
    id: z.string(),
    name: z.string().min(1, t('Name is required')),
    account: z
      .string()
      .min(1, t('Storage Account is required'))
      .pipe(
        z
          .string()
          .regex(/^[a-z0-9]{3,24}$/, t('Must be 3-24 lowercase letters and numbers'))
      ),
    container: z.string().min(1, t('Container is required')),
    tenant_id: z.string().min(1, t('Tenant ID is required')),
    client_id: z.string().min(1, t('Client ID is required')),
    client_secret: secretAlreadySet
      ? z.string()
      : z.string().min(1, t('Client Secret is required')),
    prefix: z.string(),
    layoutType: z.string(),
    layoutCasing: z.string(),
  });

  const defaultValues: z.input<typeof schema> = {
    id: id ?? uniqueId(),
    name: name ?? '',
    account: account ?? '',
    container: container ?? '',
    tenant_id: tenant_id ?? '',
    client_id: client_id ?? '',
    client_secret: '',
    prefix: prefix ?? '',
    layoutType: layout?.type ?? 'native',
    layoutCasing: layout?.casing ?? 'default',
  };

  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues,
    validators: {onDynamic: schema},
    onSubmit: ({value}) => {
      const parsedValue = schema.parse(value);
      const data: AzureSubmitData = {
        ...preservedConfig,
        id: parsedValue.id,
        name: parsedValue.name,
        account: parsedValue.account,
        container: parsedValue.container,
        tenant_id: parsedValue.tenant_id,
        client_id: parsedValue.client_id,
        type: CustomRepoType.AZURE,
        'layout.type': parsedValue.layoutType,
        'layout.casing': parsedValue.layoutCasing,
        prefix: parsedValue.prefix || undefined,
        ...(parsedValue.client_secret
          ? {client_secret: parsedValue.client_secret}
          : secretAlreadySet
            ? {client_secret: {'hidden-secret': true}}
            : {}),
      };
      return onSubmit(data);
    },
  });

  return (
    <form.AppForm form={form}>
      <Header closeButton>
        <Title>
          <RepositoryTitle type={CustomRepoType.AZURE} isEditing={!!sourceConfig} />
        </Title>
      </Header>
      <Body>
        <Stack gap="xl">
          <form.AppField name="name">
            {field => (
              <field.Layout.Stack
                label={t('Name')}
                hintText={t('A display name for this repository')}
                required
              >
                <field.Input
                  value={field.state.value}
                  onChange={field.handleChange}
                  placeholder={t('New Repository')}
                />
              </field.Layout.Stack>
            )}
          </form.AppField>
          <form.AppField name="account">
            {field => (
              <field.Layout.Stack
                label={t('Storage Account')}
                hintText={t('Name of the Azure storage account.')}
                required
              >
                <field.Input
                  value={field.state.value}
                  onChange={field.handleChange}
                  placeholder="storageaccount"
                />
              </field.Layout.Stack>
            )}
          </form.AppField>
          <form.AppField name="container">
            {field => (
              <field.Layout.Stack
                label={t('Container')}
                hintText={t('Name of the blob container.')}
                required
              >
                <field.Input
                  value={field.state.value}
                  onChange={field.handleChange}
                  placeholder="symbols"
                />
              </field.Layout.Stack>
            )}
          </form.AppField>
          <form.AppField name="tenant_id">
            {field => (
              <field.Layout.Stack
                label={t('Tenant ID')}
                hintText={t('The Microsoft Entra tenant (directory) ID.')}
                required
              >
                <field.Input
                  value={field.state.value}
                  onChange={field.handleChange}
                  placeholder="00000000-0000-0000-0000-000000000000"
                />
              </field.Layout.Stack>
            )}
          </form.AppField>
          <form.AppField name="client_id">
            {field => (
              <field.Layout.Stack
                label={t('Client ID')}
                hintText={tct(
                  'Application (client) ID of a service principal with the [role] role on the container.',
                  {role: <code>Storage Blob Data Reader</code>}
                )}
                required
              >
                <field.Input
                  value={field.state.value}
                  onChange={field.handleChange}
                  placeholder="00000000-0000-0000-0000-000000000000"
                />
              </field.Layout.Stack>
            )}
          </form.AppField>
          <form.AppField name="client_secret">
            {field => (
              <field.Layout.Stack label={t('Client Secret')} required={!secretAlreadySet}>
                <field.Password
                  value={field.state.value}
                  onChange={field.handleChange}
                  placeholder={
                    secretAlreadySet ? t('(Client Secret unchanged)') : undefined
                  }
                />
              </field.Layout.Stack>
            )}
          </form.AppField>
          <form.AppField name="prefix">
            {field => (
              <field.Layout.Stack
                label={t('Root Path')}
                hintText={t(
                  'The path at which files are located within this repository.'
                )}
              >
                <field.Input
                  value={field.state.value}
                  onChange={field.handleChange}
                  placeholder="/"
                />
              </field.Layout.Stack>
            )}
          </form.AppField>
          <form.AppField name="layoutType">
            {field => (
              <field.Layout.Stack
                label={t('Directory Layout')}
                hintText={t('The layout of the folder structure.')}
              >
                <field.Select
                  value={field.state.value}
                  onChange={field.handleChange}
                  options={LAYOUT_OPTIONS}
                />
              </field.Layout.Stack>
            )}
          </form.AppField>
          <form.AppField name="layoutCasing">
            {field => (
              <field.Layout.Stack
                label={t('Path Casing')}
                hintText={t('The case of files and folders.')}
              >
                <field.Select
                  value={field.state.value}
                  onChange={field.handleChange}
                  options={CASING_OPTIONS}
                />
              </field.Layout.Stack>
            )}
          </form.AppField>
        </Stack>
      </Body>
      <Footer>
        <form.SubmitButton>{t('Save changes')}</form.SubmitButton>
      </Footer>
    </form.AppForm>
  );
}
