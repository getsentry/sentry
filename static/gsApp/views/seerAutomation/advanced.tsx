import {Fragment} from 'react';
import {mutationOptions} from '@tanstack/react-query';
import {z} from 'zod';

import {LinkButton} from '@sentry/scraps/button';
import {AutoSaveForm, DisplayField, FieldGroup} from '@sentry/scraps/form';
import {Stack} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';

import {updateOrganization} from 'sentry/actionCreators/organizations';
import {AnalyticsArea} from 'sentry/components/analyticsArea';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {t, tct} from 'sentry/locale';
import type {Organization} from 'sentry/types/organization';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {useShowAutomationSteps} from 'sentry/utils/seer/automationSteps';
import {useCanWriteSettings} from 'sentry/utils/seer/useCanWriteSettings';
import {useOrganization} from 'sentry/utils/useOrganization';
import {SettingsPageHeader} from 'sentry/views/settings/components/settingsPageHeader';

import {InvestigationSlackChannelField} from 'getsentry/views/seerAutomation/components/investigationSlackChannelField';
import {SeerSettingsPageBanners} from 'getsentry/views/seerAutomation/components/seerSettingsPageBanners';
import {useSeerMissingRepository} from 'getsentry/views/seerAutomation/hooks/useSeerMissingRepository';

const schema = z.object({enableSeerCoding: z.boolean()});

export default function SeerAutomationAdvancedSettings() {
  const organization = useOrganization();
  const showAutomationSteps = useShowAutomationSteps();
  const subtitleLinks = {
    autofix: (
      <ExternalLink href="https://docs.sentry.io/product/ai-in-sentry/seer/autofix/" />
    ),
    docs: (
      <ExternalLink href="https://docs.sentry.io/product/ai-in-sentry/seer/#seer-capabilities" />
    ),
  };
  const canWrite = useCanWriteSettings();
  const missingRepository = useSeerMissingRepository();

  const orgEndpoint = getApiUrl('/organizations/$organizationIdOrSlug/', {
    path: {organizationIdOrSlug: organization.slug},
  });
  const orgMutationOpts = mutationOptions({
    mutationFn: (data: Partial<Organization>) =>
      fetchMutation<Organization>({method: 'PUT', url: orgEndpoint, data}),
    onSuccess: updateOrganization,
  });

  return (
    <AnalyticsArea name="advanced">
      <SentryDocumentTitle title={t('Advanced Settings')} />
      <SettingsPageHeader
        title={t('Advanced Settings')}
        subtitle={
          showAutomationSteps
            ? tct(
                'Configure how Seer works with your codebase. [autofix:Autofix] will triage your Issues as they are created, and can automatically send them to a coding agent for Root Cause Analysis, Solution generation, and PR creation. [docs:Read the docs] to learn what Seer can do.',
                subtitleLinks
              )
            : tct(
                'Configure how Seer works with your codebase. [autofix:Autofix] uses your code to find the Root Cause of an issue, generate a Solution, and open a PR. [docs:Read the docs] to learn what Seer can do.',
                subtitleLinks
              )
        }
      />
      <Stack gap="lg" flex="1" minHeight="0">
        <SeerSettingsPageBanners />
        <FieldGroup>
          {missingRepository ? (
            <DisplayField.Row
              label={t('Enable Code Generation')}
              hintText={t(
                'Seer can create PRs or branches once you connect a GitHub or GitLab repository.'
              )}
            >
              <LinkButton size="sm" to={`/settings/${organization.slug}/repos/`}>
                {t('Connect a repository')}
              </LinkButton>
            </DisplayField.Row>
          ) : (
            <AutoSaveForm
              name="enableSeerCoding"
              schema={schema}
              initialValue={organization.enableSeerCoding ?? true}
              mutationOptions={orgMutationOpts}
            >
              {field => (
                <field.Layout.Row
                  label={t('Enable Code Generation')}
                  hintText={tct(
                    'Allow Seer to create PRs or branches in your repositories. This does not impact chat sessions where Seer Agent can always suggest code snippets or give examples. [docs:Read the docs] to learn more.',
                    {
                      docs: (
                        <ExternalLink href="https://docs.sentry.io/product/ai-in-sentry/seer/autofix/#code-generation" />
                      ),
                    }
                  )}
                >
                  <field.Switch
                    checked={field.state.value}
                    onChange={field.handleChange}
                    disabled={!canWrite}
                  />
                </field.Layout.Row>
              )}
            </AutoSaveForm>
          )}
          {organization.features.includes('investigations-first-class-slack') ? (
            <Fragment>
              <InvestigationSlackChannelField
                channelField="seerInvestigationSlackChannelId"
                label={t('Anomaly Investigation Alerts Channel')}
                hintText={t(
                  'The ID of the Slack channel Seer posts in when an investigation of an anomaly needs your attention.'
                )}
              />
              <InvestigationSlackChannelField
                channelField="seerBreachedMetricsSlackChannelId"
                label={t('Breached Metric Investigation Alerts Channel')}
                hintText={t(
                  'The ID of the Slack channel Seer posts in when an investigation of a breached metric needs your attention.'
                )}
              />
            </Fragment>
          ) : null}
        </FieldGroup>
      </Stack>
    </AnalyticsArea>
  );
}
