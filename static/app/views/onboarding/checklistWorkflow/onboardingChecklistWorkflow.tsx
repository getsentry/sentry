import {Fragment, useState, type ReactNode} from 'react';

import {CompactSelect} from '@sentry/scraps/compactSelect';
import {Disclosure} from '@sentry/scraps/disclosure';
import {Stack} from '@sentry/scraps/layout';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {Heading, Text} from '@sentry/scraps/text';

import {
  getHandoffGuideUrl,
  getHandoffPrompt,
} from 'sentry/components/agentHandoff/handoffPrompt';
import {AgentHandoffFlow} from 'sentry/components/agentHandoff/types';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {useLoadGettingStarted} from 'sentry/components/onboarding/gettingStartedDoc/utils/useLoadGettingStarted';
import {platforms} from 'sentry/data/platforms';
import {t} from 'sentry/locale';
import type {PlatformKey} from 'sentry/types/platform';
import type {PlatformIntegration, Project} from 'sentry/types/project';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useProjects} from 'sentry/utils/useProjects';

import {getPlatformProducts} from './getPlatformProducts';
import {
  getProjectSignals,
  isDefaultPlatform,
  NEW_PROJECT_DEFAULTS,
  pickOnboardingProject,
} from './pickProject';
import {useChecklistScmData, type RepoScan} from './useChecklistScmData';

// Deprecated platforms have no install docs to hand off to.
const FRAMEWORKS = platforms.filter(platform => !platform.deprecated);

const MASKED_HANDOFF_CODE = 'sntryh_****';

function Section({
  children,
  step,
  title,
}: {
  children: ReactNode;
  step: number;
  title: string;
}) {
  return (
    <Stack as="section" gap="md" aria-label={title}>
      <Heading as="h2">{`${step}. ${title}`}</Heading>
      {children}
    </Stack>
  );
}

function Loading({label}: {label: string}) {
  return (
    <Stack gap="xs">
      <Text variant="muted">{label}</Text>
      <LoadingIndicator size={16} />
    </Stack>
  );
}

function Dump({value}: {value: unknown}) {
  return (
    <Text as="div" monospace size="sm" wrap="pre-wrap">
      {JSON.stringify(value, null, 2)}
    </Text>
  );
}

function DumpDisclosure({title, value}: {title: string; value: unknown}) {
  return (
    <Disclosure size="sm">
      <Disclosure.Title>{title}</Disclosure.Title>
      <Disclosure.Content>
        <Dump value={value} />
      </Disclosure.Content>
    </Disclosure>
  );
}

function firstDetectedPlatform(repoScans: RepoScan[]): PlatformKey | null {
  for (const scan of repoScans) {
    const [best] = scan.detectedPlatforms.toSorted((a, b) => b.priority - a.priority);
    if (best) {
      return best.platform;
    }
  }
  return null;
}

/**
 * Loads every piece of data the checklist onboarding steps need and dumps it
 * in step order. Read-only: actions that would write (creating a project,
 * setting its platform, minting a handoff code) are described, not run.
 */
export function OnboardingChecklistWorkflow() {
  const organization = useOrganization();
  const {projects, initiallyLoaded: projectsLoaded} = useProjects();
  const scm = useChecklistScmData();
  const [chosenPlatform, setChosenPlatform] = useState<PlatformKey | null>(null);

  const projectPick = projectsLoaded ? pickOnboardingProject(projects) : null;
  const pickedProject =
    projectPick && projectPick.kind !== 'create' ? projectPick.project : null;

  const detectedPlatform = firstDetectedPlatform(scm.repoScans);
  const projectPlatform =
    pickedProject && !isDefaultPlatform(pickedProject.platform)
      ? (pickedProject.platform ?? null)
      : null;
  const selectedPlatformKey = chosenPlatform ?? detectedPlatform ?? projectPlatform;
  const selectedPlatform = FRAMEWORKS.find(p => p.id === selectedPlatformKey);

  return (
    <Stack as="main" gap="2xl" padding="3xl" maxWidth="960px">
      <Heading as="h1">{t('Onboarding checklist')}</Heading>

      <Section step={1} title={t('Project')}>
        {projectPick === null ? (
          <Loading label={t('Loading projects')} />
        ) : projectPick.kind === 'create' ? (
          <Fragment>
            <Text>{t('No projects. Would create one with:')}</Text>
            <Dump value={NEW_PROJECT_DEFAULTS} />
          </Fragment>
        ) : (
          <Fragment>
            <Text>
              {projectPick.kind === 'only'
                ? t('Only project: %s', projectPick.project.slug)
                : t(
                    'Picked from %s projects: %s',
                    projects.length,
                    projectPick.project.slug
                  )}
            </Text>
            <DumpDisclosure
              title={t('Ranked projects (%s)', projectPick.ranked.length)}
              value={projectPick.ranked.map(project => ({
                slug: project.slug,
                platform: project.platform ?? null,
                dateCreated: project.dateCreated,
                signals: getProjectSignals(project),
              }))}
            />
          </Fragment>
        )}
      </Section>

      <Section step={2} title={t('Source control')}>
        {scm.providers.isPending ? (
          <Loading label={t('Loading SCM providers and connected integrations')} />
        ) : scm.providers.isError ? (
          <Text variant="danger">{t('Failed to load SCM providers')}</Text>
        ) : (
          <Fragment>
            <DumpDisclosure
              title={t('Providers (%s)', scm.providers.scmProviders.length)}
              value={scm.providers.scmProviders.map(p => p.key)}
            />
            <DumpDisclosure
              title={t('Connected (%s)', scm.providers.activeIntegrations.length)}
              value={scm.providers.activeIntegrations.map(i => ({
                id: i.id,
                provider: i.provider.key,
                name: i.name,
              }))}
            />
            {scm.integrationRepos.map(entry => (
              <Stack key={entry.integration.id} gap="xs">
                {entry.isPending ? (
                  <Loading
                    label={t('Loading repos exposed by %s', entry.integration.name)}
                  />
                ) : entry.isError ? (
                  <Text variant="danger">
                    {t('Failed to load repos exposed by %s', entry.integration.name)}
                  </Text>
                ) : (
                  <DumpDisclosure
                    title={t(
                      'Repos exposed by %s (%s): %s',
                      entry.integration.name,
                      entry.integration.provider.key,
                      entry.repos.length
                    )}
                    value={entry.repos.map(repo => repo.identifier)}
                  />
                )}
              </Stack>
            ))}
          </Fragment>
        )}
      </Section>

      <Section step={3} title={t('Repo scan')}>
        {scm.linkedRepos.isPending ? (
          <Loading label={t('Loading repos linked to Sentry')} />
        ) : scm.linkedRepos.isError ? (
          <Text variant="danger">{t('Failed to load linked repos')}</Text>
        ) : scm.repoScans.length === 0 ? (
          <Text>
            {t(
              '%s linked repos, none on a provider that supports scanning.',
              scm.linkedRepos.repos.length
            )}
          </Text>
        ) : (
          scm.repoScans.map(scan => (
            <Stack key={scan.repository.id} gap="xs">
              {scan.isPending ? (
                <Loading label={t('Scanning %s', scan.repository.name)} />
              ) : scan.isError ? (
                <Text variant="danger">
                  {t('Scan failed for %s', scan.repository.name)}
                </Text>
              ) : (
                <DumpDisclosure
                  title={t(
                    '%s: %s detected',
                    scan.repository.name,
                    scan.detectedPlatforms.length
                  )}
                  value={scan.detectedPlatforms.map(p => ({
                    platform: p.platform,
                    language: p.language,
                    confidence: p.confidence,
                    priority: p.priority,
                  }))}
                />
              )}
            </Stack>
          ))
        )}
      </Section>

      <Section step={4} title={t('Framework')}>
        <DumpDisclosure
          title={t('Supported frameworks (%s)', FRAMEWORKS.length)}
          value={FRAMEWORKS.map(p => p.id)}
        />
        <CompactSelect
          search
          value={selectedPlatformKey ?? undefined}
          onChange={option => setChosenPlatform(option.value)}
          options={FRAMEWORKS.map(p => ({value: p.id, label: p.name}))}
          trigger={triggerProps => (
            <OverlayTrigger.Button {...triggerProps}>
              {selectedPlatform?.name ?? t('Pick a framework')}
            </OverlayTrigger.Button>
          )}
        />
        <Dump
          value={{
            selected: selectedPlatformKey,
            source: chosenPlatform
              ? 'user'
              : detectedPlatform
                ? 'repo scan'
                : projectPlatform
                  ? 'project'
                  : null,
          }}
        />
        {pickedProject &&
        selectedPlatformKey &&
        isDefaultPlatform(pickedProject.platform) ? (
          <Text>
            {t(
              'Would set the platform of %s to %s.',
              pickedProject.slug,
              selectedPlatformKey
            )}
          </Text>
        ) : null}
      </Section>

      <Section step={5} title={t('Products')}>
        {selectedPlatformKey ? (
          <Dump value={getPlatformProducts(selectedPlatformKey)} />
        ) : (
          <Text variant="muted">{t('Pick a framework first.')}</Text>
        )}
      </Section>

      <Section step={6} title={t('Install')}>
        <Text bold>{t('Agent prompt')}</Text>
        <Text monospace>
          {getHandoffPrompt(AgentHandoffFlow.ONBOARDING, null, {
            url: getHandoffGuideUrl(),
            code: MASKED_HANDOFF_CODE,
          })}
        </Text>
        <Text variant="muted">
          {t(
            'The handoff code is minted on copy, which writes, so it stays masked here.'
          )}
        </Text>
        <Text bold>{t('Install with curl')}</Text>
        <Text monospace>{'curl https://cli.sentry.dev/install/[token] | bash'}</Text>
        <Text bold>{t('Manual setup')}</Text>
        {selectedPlatform && pickedProject ? (
          <ManualDocs
            orgSlug={organization.slug}
            platform={selectedPlatform}
            project={pickedProject}
          />
        ) : (
          <Text variant="muted">
            {t('Docs load once there is a project and a framework.')}
          </Text>
        )}
      </Section>
    </Stack>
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

  const docSections = gettingStarted.docs ? Object.keys(gettingStarted.docs) : [];

  if (gettingStarted.isLoading) {
    return <Loading label={t('Loading %s docs', platform.name)} />;
  }
  if (gettingStarted.isError) {
    return <Text variant="danger">{t('Failed to load project keys')}</Text>;
  }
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
