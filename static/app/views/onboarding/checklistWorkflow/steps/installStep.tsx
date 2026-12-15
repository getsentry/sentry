import {Fragment} from 'react';

import {Text} from '@sentry/scraps/text';

import {
  getHandoffGuideUrl,
  getHandoffPrompt,
} from 'sentry/components/agentHandoff/handoffPrompt';
import {AgentHandoffFlow} from 'sentry/components/agentHandoff/types';
import {useLoadGettingStarted} from 'sentry/components/onboarding/gettingStartedDoc/utils/useLoadGettingStarted';
import {t} from 'sentry/locale';
import type {PlatformIntegration, Project} from 'sentry/types/project';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useChecklistSelections} from 'sentry/views/onboarding/checklistWorkflow/checklistContext';
import {useChecklistData} from 'sentry/views/onboarding/checklistWorkflow/checklistDataContext';
import {
  Dump,
  DumpDisclosure,
  Loading,
} from 'sentry/views/onboarding/checklistWorkflow/checklistDebug';
import {ChecklistStep} from 'sentry/views/onboarding/checklistWorkflow/checklistLayout';
import {FRAMEWORKS} from 'sentry/views/onboarding/checklistWorkflow/frameworks';
import {
  isDefaultPlatform,
  NEW_PROJECT_DEFAULTS,
} from 'sentry/views/onboarding/checklistWorkflow/pickProject';

const MASKED_HANDOFF_CODE = 'sntryh_****';

export function InstallStep() {
  const organization = useOrganization();
  const {projectPick} = useChecklistData();
  const {selections} = useChecklistSelections();
  const framework = FRAMEWORKS.find(p => p.id === selections.platform);
  const project =
    projectPick && projectPick.kind !== 'create' ? projectPick.project : null;

  return (
    <ChecklistStep
      title={t('Set up Sentry')}
      description={t('Use a coding agent, the CLI, or follow the steps yourself.')}
    >
      <Text bold>{t('Project')}</Text>
      {projectPick === null ? (
        <Loading label={t('Loading projects')} />
      ) : project ? (
        <Text>
          {framework && isDefaultPlatform(project.platform)
            ? t('Would use %s and set its platform to %s.', project.slug, framework.id)
            : t('Would use %s.', project.slug)}
        </Text>
      ) : (
        <Text>
          {t(
            'No projects. Would create %s with platform %s.',
            NEW_PROJECT_DEFAULTS.name,
            framework?.id ?? NEW_PROJECT_DEFAULTS.platform
          )}
        </Text>
      )}

      <Text bold>{t('Products')}</Text>
      <Dump value={selections.products ?? []} />

      {selections.dataCollection ? (
        <Fragment>
          <Text bold>{t('Data collection')}</Text>
          <Dump value={selections.dataCollection} />
        </Fragment>
      ) : null}

      <Text bold>{t('Agent prompt')}</Text>
      <Text monospace>
        {getHandoffPrompt(AgentHandoffFlow.ONBOARDING, null, {
          url: getHandoffGuideUrl(),
          code: MASKED_HANDOFF_CODE,
        })}
      </Text>
      <Text variant="muted">
        {t('The handoff code is minted on copy, which writes, so it stays masked here.')}
      </Text>

      <Text bold>{t('Install with curl')}</Text>
      <Text monospace>{'curl https://cli.sentry.dev/install/[token] | bash'}</Text>

      <Text bold>{t('Manual setup')}</Text>
      {framework && project ? (
        <ManualDocs orgSlug={organization.slug} platform={framework} project={project} />
      ) : (
        <Text variant="muted">
          {t('Docs load once there is a project and a framework.')}
        </Text>
      )}
    </ChecklistStep>
  );
}

function ManualDocs({
  orgSlug,
  platform,
  project,
}: {
  orgSlug: string;
  platform: PlatformIntegration;
  project: Project;
}) {
  const gettingStarted = useLoadGettingStarted({
    orgSlug,
    platform,
    projSlug: project.slug,
  });

  if (gettingStarted.isLoading) {
    return <Loading label={t('Loading %s docs', platform.name)} />;
  }
  if (gettingStarted.isError) {
    return <Text variant="danger">{t('Failed to load project keys')}</Text>;
  }

  const docSections = gettingStarted.docs ? Object.keys(gettingStarted.docs) : [];
  return (
    <DumpDisclosure
      title={t('%s docs (%s sections)', platform.name, docSections.length)}
      value={{
        platform: platform.id,
        hasDocs: docSections.length > 0,
        docSections,
        dsn: gettingStarted.dsn?.public ?? null,
      }}
    />
  );
}
