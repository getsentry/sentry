import {useState} from 'react';
import styled from '@emotion/styled';
import {IconClock} from '@sentry/icons/clock';
import {IconFire} from '@sentry/icons/fire';
import {parseAsStringLiteral, useQueryState} from 'nuqs';

import {Tag} from '@sentry/scraps/badge';
import {Button} from '@sentry/scraps/button';
import {Input} from '@sentry/scraps/input';
import {Container, Flex, Grid, Stack} from '@sentry/scraps/layout';
import {Heading, Text} from '@sentry/scraps/text';
import {TextArea} from '@sentry/scraps/textarea';

import {NotFound} from 'sentry/components/errors/notFound';
import {InteractionStateLayer} from 'sentry/components/interactionStateLayer';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {t} from 'sentry/locale';
import {useOrganization} from 'sentry/utils/useOrganization';
import {TopBar} from 'sentry/views/navigation/topBar';
import {
  getAutomationsPath,
  useAutomationsEnabled,
} from 'sentry/views/seerWorkflows/utils';

import {MetricAutomationForm} from './metricAutomationForm';
import {
  MAX_PROMPT_LENGTH,
  ScheduledInvestigationForm,
} from './scheduledInvestigationForm';

/**
 * What the user started from: their own prompt or one of the templates
 */
const STARTING_POINTS = ['prompt', 'breached_metrics', 'agentic_triage'] as const;

type StartingPoint = (typeof STARTING_POINTS)[number];

// Pushes history so the browser's back button returns to the first step
const startParser = parseAsStringLiteral(STARTING_POINTS).withOptions({history: 'push'});

function getSubtitle(start: StartingPoint): string {
  switch (start) {
    case 'prompt':
      return t('Choose when your prompt runs and what it can reach.');
    case 'agentic_triage':
      return t('Seer triages and fixes your most fixable issues on a schedule.');
    case 'breached_metrics':
      return t('Connect metric monitors so Seer can investigate what caused a breach.');
    default:
      return '';
  }
}

export default function NewAutomationPage() {
  const organization = useOrganization();
  const enabled = useAutomationsEnabled();
  // Synced with ?start=. Without it the page asks what the automation should do
  const [start, setStart] = useQueryState('start', startParser);
  // Carried from the first step into the form. Lost on reload, like any unsaved form
  const [name, setName] = useState('');
  const [prompt, setPrompt] = useState('');

  if (!enabled) {
    return <NotFound />;
  }

  const trimmedName = name.trim();
  const trimmedPrompt = prompt.trim();

  return (
    <SentryDocumentTitle title={t('Create automation')} orgSlug={organization.slug}>
      <Stack padding="xl" gap="xl" containerType="inline-size">
        <TopBar.Slot
          name="breadcrumbs"
          title={{type: 'page-title', label: t('Create automation')}}
          items={[
            {
              type: 'link',
              label: t('Automations'),
              to: getAutomationsPath(organization.slug),
            },
          ]}
        />
        {start === null ? (
          <Flex justify="center" paddingTop="3xl">
            <Stack gap="2xl" width="100%" maxWidth="720px">
              <form
                onSubmit={event => {
                  event.preventDefault();
                  if (trimmedPrompt) {
                    setStart('prompt');
                  }
                }}
              >
                <Stack gap="lg">
                  <Heading as="h1" size="xl" align="center">
                    {t('What do you want your automation to do?')}
                  </Heading>
                  <Input
                    aria-label={t('Automation name')}
                    placeholder={t('Automation name')}
                    value={name}
                    maxLength={64}
                    onChange={event => setName(event.target.value)}
                  />
                  <TextArea
                    aria-label={t('Prompt')}
                    placeholder={t(
                      'What should Seer do on each run? e.g. Summarize the new errors in checkout since the last run.'
                    )}
                    value={prompt}
                    rows={4}
                    maxLength={MAX_PROMPT_LENGTH}
                    autosize
                    onChange={event => setPrompt(event.target.value)}
                  />
                  <Flex justify="center">
                    <Button type="submit" variant="primary" disabled={!trimmedPrompt}>
                      {t('Continue')}
                    </Button>
                  </Flex>
                </Stack>
              </form>
              <Stack gap="lg">
                <Text variant="muted" align="center">
                  {t('Or start from a template:')}
                </Text>
                <Grid columns={{zero: '1fr', sm: '1fr 1fr'}} gap="lg">
                  <TemplateCard
                    title={t('Breached Metrics')}
                    description={t(
                      'Monitors backend metrics and investigates why certain key metrics were breached.'
                    )}
                    trigger={
                      <Tag variant="muted" icon={<IconFire />}>
                        {t('Triggered by new metric issues')}
                      </Tag>
                    }
                    onClick={() => setStart('breached_metrics')}
                  />
                  <TemplateCard
                    title={t('Agentic Triage')}
                    description={t(
                      'Automatically triage and fix your most fixable issues.'
                    )}
                    trigger={
                      <Tag variant="muted" icon={<IconClock />}>
                        {t('Runs every night at midnight')}
                      </Tag>
                    }
                    onClick={() => setStart('agentic_triage')}
                  />
                </Grid>
              </Stack>
            </Stack>
          </Flex>
        ) : (
          <Stack gap="xl">
            <Stack gap="sm">
              <Heading as="h1" size="xl">
                {t('Create automation')}
              </Heading>
              <Text variant="muted">{getSubtitle(start)}</Text>
            </Stack>
            {start === 'breached_metrics' ? (
              <MetricAutomationForm mode="create" initialName={trimmedName} />
            ) : start === 'agentic_triage' ? (
              <ScheduledInvestigationForm
                mode="create"
                initialName={trimmedName || t('Agentic Triage')}
              />
            ) : (
              <ScheduledInvestigationForm
                mode="create"
                initialName={trimmedName}
                initialPrompt={trimmedPrompt}
              />
            )}
          </Stack>
        )}
      </Stack>
    </SentryDocumentTitle>
  );
}

function TemplateCard({
  title,
  description,
  trigger,
  onClick,
}: {
  description: string;
  onClick: () => void;
  title: string;
  trigger: React.ReactNode;
}) {
  return (
    <CardButton type="button" onClick={onClick}>
      <InteractionStateLayer />
      <Container borderColor="primary" radius="md" padding="xl" height="100%">
        <Stack gap="sm" align="start">
          <Text bold size="lg">
            {title}
          </Text>
          <Text>{description}</Text>
          {trigger}
        </Stack>
      </Container>
    </CardButton>
  );
}

// eslint-disable-next-line @sentry/scraps/prefer-primitives -- A whole card is one button, which Button can't lay out.
const CardButton = styled('button')`
  position: relative;
  padding: 0;
  border: none;
  background: none;
  text-align: left;
  border-radius: ${p => p.theme.radius.md};
`;
