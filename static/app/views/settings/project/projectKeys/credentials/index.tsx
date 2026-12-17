import {Fragment, useMemo} from 'react';
import {useLocation} from 'react-router';
import {
  createSerializer,
  parseAsBoolean,
  parseAsStringLiteral,
  useQueryState,
} from 'nuqs';
import {z} from 'zod';

import {defaultFormValidators, ScrapsForm, useScrapsForm} from '@sentry/scraps/form';
import {Stack} from '@sentry/scraps/layout';
import {ExternalLink, Link} from '@sentry/scraps/link';
import {Tabs} from '@sentry/scraps/tabs';

import {InputCopyButton} from 'sentry/components/textCopyInput';
import {t, tct} from 'sentry/locale';
import type {ProjectKey} from 'sentry/types/project';
import {selectText} from 'sentry/utils/selectText';
import {FieldList} from 'sentry/views/settings/project/projectKeys/fieldList';

import {HerokuTab} from './heroku';
import {OtlpTab} from './otlp';
import {VercelTab} from './vercel';

type Props = {
  data: ProjectKey;
  projectId: string;
  showMinidump?: boolean;
  showProjectId?: boolean;
  showPublicKey?: boolean;
  showSecretKey?: boolean;
  showSecurityEndpoint?: boolean;
  showUnreal?: boolean;
};

type TabValue =
  | 'otlp'
  | 'security'
  | 'minidump'
  | 'unreal'
  | 'vercel'
  | 'heroku'
  | 'credentials';

interface TabConfig {
  key: TabValue;
  label: string;
  visible: boolean;
}

interface SecurityTabProps {
  securityEndpoint: string;
}

const securitySchema = z.object({securityEndpoint: z.string()});

function SecurityTab({securityEndpoint}: SecurityTabProps) {
  const form = useScrapsForm({
    defaultValues: {securityEndpoint},
    validators: defaultFormValidators(securitySchema),
  });

  return (
    <ScrapsForm form={form}>
      <FieldList>
        <form.Field name="securityEndpoint">
          {field => (
            <field.Layout.Stack
              label={t('Security Header Endpoint')}
              hintText={tct(
                'Use your security header endpoint for features like [link].',
                {
                  link: (
                    <ExternalLink href="https://docs.sentry.io/product/security-policy-reporting/">
                      {t('CSP reports')}
                    </ExternalLink>
                  ),
                }
              )}
            >
              <field.Input
                readOnly
                dir="ltr"
                value={field.value}
                onClick={event => selectText(event.currentTarget)}
                trailingItems={<InputCopyButton text={field.value} />}
              />
            </field.Layout.Stack>
          )}
        </form.Field>
      </FieldList>
    </ScrapsForm>
  );
}

interface MinidumpTabProps {
  minidumpEndpoint: string;
}

const minidumpSchema = z.object({minidumpEndpoint: z.string()});

function MinidumpTab({minidumpEndpoint}: MinidumpTabProps) {
  const form = useScrapsForm({
    defaultValues: {minidumpEndpoint},
    validators: defaultFormValidators(minidumpSchema),
  });

  return (
    <ScrapsForm form={form}>
      <FieldList>
        <form.Field name="minidumpEndpoint">
          {field => (
            <field.Layout.Stack
              label={t('Minidump Endpoint')}
              hintText={tct(
                'Use this endpoint to upload [link], for example with Electron, Crashpad or Breakpad.',
                {
                  link: (
                    <ExternalLink href="https://docs.sentry.io/platforms/native/guides/minidumps/">
                      minidump crash reports
                    </ExternalLink>
                  ),
                }
              )}
            >
              <field.Input
                readOnly
                dir="ltr"
                value={field.value}
                onClick={event => selectText(event.currentTarget)}
                trailingItems={<InputCopyButton text={field.value} />}
              />
            </field.Layout.Stack>
          )}
        </form.Field>
      </FieldList>
    </ScrapsForm>
  );
}

interface UnrealTabProps {
  unrealEndpoint: string;
}

const unrealSchema = z.object({unrealEndpoint: z.string()});

function UnrealTab({unrealEndpoint}: UnrealTabProps) {
  const form = useScrapsForm({
    defaultValues: {unrealEndpoint},
    validators: defaultFormValidators(unrealSchema),
  });

  return (
    <ScrapsForm form={form}>
      <FieldList>
        <form.Field name="unrealEndpoint">
          {field => (
            <field.Layout.Stack
              label={t('Unreal Engine Endpoint')}
              hintText={t('Use this endpoint to configure your UE Crash Reporter.')}
            >
              <field.Input
                readOnly
                dir="ltr"
                value={field.value}
                onClick={event => selectText(event.currentTarget)}
                trailingItems={<InputCopyButton text={field.value} />}
              />
            </field.Layout.Stack>
          )}
        </form.Field>
      </FieldList>
    </ScrapsForm>
  );
}

interface CredentialsTabProps {
  projectId: string;
  publicKey: string;
  secretKey: string;
  showProjectId: boolean;
  showPublicKey: boolean;
  showSecretKey: boolean;
}

const credentialsSchema = z.object({
  publicKey: z.string(),
  secretKey: z.string(),
  projectId: z.string(),
});

function CredentialsTab({
  publicKey,
  secretKey,
  projectId,
  showPublicKey,
  showSecretKey,
  showProjectId,
}: CredentialsTabProps) {
  const form = useScrapsForm({
    defaultValues: {publicKey, secretKey, projectId},
    validators: defaultFormValidators(credentialsSchema),
  });

  return (
    <ScrapsForm form={form}>
      <FieldList>
        {showPublicKey && (
          <form.Field name="publicKey">
            {field => (
              <field.Layout.Stack label={t('Public Key')}>
                <field.Input
                  readOnly
                  dir="ltr"
                  value={field.value}
                  onClick={event => selectText(event.currentTarget)}
                  trailingItems={<InputCopyButton text={field.value} />}
                />
              </field.Layout.Stack>
            )}
          </form.Field>
        )}
        {showSecretKey && (
          <form.Field name="secretKey">
            {field => (
              <field.Layout.Stack label={t('Secret Key')}>
                <field.Input
                  readOnly
                  dir="ltr"
                  value={field.value}
                  onClick={event => selectText(event.currentTarget)}
                  trailingItems={<InputCopyButton text={field.value} />}
                />
              </field.Layout.Stack>
            )}
          </form.Field>
        )}
        {showProjectId && (
          <form.Field name="projectId">
            {field => (
              <field.Layout.Stack label={t('Project ID')}>
                <field.Input
                  readOnly
                  dir="ltr"
                  value={field.value}
                  onClick={event => selectText(event.currentTarget)}
                  trailingItems={<InputCopyButton text={field.value} />}
                />
              </field.Layout.Stack>
            )}
          </form.Field>
        )}
      </FieldList>
    </ScrapsForm>
  );
}

const serializeCredentialsQuery = createSerializer({showDeprecated: parseAsBoolean});

export function ProjectKeyCredentials({
  data,
  projectId,
  showMinidump = true,
  showProjectId = false,
  showPublicKey = false,
  showSecretKey = false,
  showSecurityEndpoint = true,
  showUnreal = true,
}: Props) {
  const location = useLocation();

  const availableTabs = useMemo<TabConfig[]>(() => {
    const tabs: TabConfig[] = [
      {
        key: 'credentials',
        label: t('Credentials'),
        visible: showPublicKey && showSecretKey && showProjectId,
      },
      {key: 'otlp', label: t('OpenTelemetry (OTLP)'), visible: true},
      {key: 'security', label: t('Security Header'), visible: showSecurityEndpoint},
      {key: 'minidump', label: t('Minidump'), visible: showMinidump},
      {key: 'unreal', label: t('Unreal Engine'), visible: showUnreal},
      {key: 'vercel', label: t('Vercel Drains'), visible: true},
      {key: 'heroku', label: t('Heroku Drains'), visible: true},
    ];
    return tabs.filter(tab => tab.visible);
  }, [
    showSecurityEndpoint,
    showMinidump,
    showUnreal,
    showPublicKey,
    showSecretKey,
    showProjectId,
  ]);

  const [showDeprecatedDsn] = useQueryState('showDeprecated', parseAsBoolean);

  const dsnForm = useScrapsForm({
    defaultValues: {
      dsn: data.dsn.public,
      deprecatedDsn: data.dsn.secret,
      useCase: data.useCase ?? '',
    },
    validators: defaultFormValidators(
      z.object({dsn: z.string(), deprecatedDsn: z.string(), useCase: z.string()})
    ),
  });

  const tabParser = useMemo(
    () => ({
      ...parseAsStringLiteral(availableTabs.map(tab => tab.key)),
      defaultValue: availableTabs[0]?.key ?? 'otlp',
    }),
    [availableTabs]
  );

  const [activeTab, setActiveTab] = useQueryState('tab', tabParser);

  const renderTabContent = () => {
    switch (activeTab) {
      case 'otlp':
        return (
          <OtlpTab
            integrationEndpoint={data.dsn.integration}
            logsEndpoint={data.dsn.otlp_logs}
            tracesEndpoint={data.dsn.otlp_traces}
            publicKey={data.public}
          />
        );
      case 'security':
        return <SecurityTab securityEndpoint={data.dsn.security} />;
      case 'minidump':
        return <MinidumpTab minidumpEndpoint={data.dsn.minidump} />;
      case 'unreal':
        return <UnrealTab unrealEndpoint={data.dsn.unreal} />;
      case 'credentials':
        return (
          <CredentialsTab
            publicKey={data.public}
            secretKey={data.secret}
            projectId={projectId}
            showPublicKey={showPublicKey}
            showSecretKey={showSecretKey}
            showProjectId={showProjectId}
          />
        );
      case 'vercel':
        return (
          <VercelTab
            integrationEndpoint={data.dsn.integration}
            publicKey={data.public}
            tracesEndpoint={data.dsn.otlp_traces}
          />
        );
      case 'heroku':
        return (
          <HerokuTab integrationEndpoint={data.dsn.integration} publicKey={data.public} />
        );
      default:
        return;
    }
  };

  return (
    <Fragment>
      <ScrapsForm form={dsnForm}>
        <FieldList>
          <dsnForm.Field name="dsn">
            {field => (
              <field.Layout.Stack
                label={t('DSN')}
                hintText={tct(
                  'The DSN tells the SDK where to send the events to. [link]',
                  {
                    link: (
                      <Link
                        to={{
                          search: serializeCredentialsQuery(location.search, {
                            showDeprecated: showDeprecatedDsn ? null : true,
                          }),
                        }}
                      >
                        {showDeprecatedDsn
                          ? t('Hide deprecated DSN')
                          : t('Show deprecated DSN')}
                      </Link>
                    ),
                  }
                )}
              >
                <field.Input
                  readOnly
                  dir="ltr"
                  value={field.value}
                  onClick={event => selectText(event.currentTarget)}
                  trailingItems={<InputCopyButton text={field.value} />}
                />
                {showDeprecatedDsn && (
                  <Stack paddingTop="2xs">
                    <dsnForm.Field name="deprecatedDsn">
                      {deprecatedField => (
                        <deprecatedField.Layout.Stack
                          label={t('Deprecated DSN')}
                          hintText={t(
                            'Deprecated DSN includes a secret which is no longer required by newer SDK versions. If you are unsure which to use, follow installation instructions for your language.'
                          )}
                        >
                          <deprecatedField.Input
                            readOnly
                            dir="ltr"
                            value={deprecatedField.value}
                            onClick={event => selectText(event.currentTarget)}
                            trailingItems={
                              <InputCopyButton text={deprecatedField.value} />
                            }
                          />
                        </deprecatedField.Layout.Stack>
                      )}
                    </dsnForm.Field>
                  </Stack>
                )}
              </field.Layout.Stack>
            )}
          </dsnForm.Field>

          {data.useCase && (
            <dsnForm.Field name="useCase">
              {field => (
                <field.Layout.Row
                  label={t('Use Case')}
                  hintText={t(
                    'Whether the DSN is for the user or for internal data submissions.'
                  )}
                >
                  <field.Input readOnly value={field.value} />
                </field.Layout.Row>
              )}
            </dsnForm.Field>
          )}
        </FieldList>
      </ScrapsForm>

      {availableTabs.length > 0 && (
        <Fragment>
          <Tabs
            aria-label={t('Client key settings')}
            value={activeTab}
            onChange={setActiveTab}
          >
            {({TabList}) => (
              <TabList>
                {availableTabs.map(tab => (
                  <TabList.Item key={tab.key}>{tab.label}</TabList.Item>
                ))}
              </TabList>
            )}
          </Tabs>
          {renderTabContent()}
        </Fragment>
      )}
    </Fragment>
  );
}
