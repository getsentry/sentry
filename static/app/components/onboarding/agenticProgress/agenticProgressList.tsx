import {useEffect, useState} from 'react';
import styled from '@emotion/styled';
import {IconCircle} from '@sentry/icons/circle';
import {IconCircleCheckmark} from '@sentry/icons/circleCheckmark';
import {IconCircleDashed} from '@sentry/icons/circleDashed';
import {IconFatal} from '@sentry/icons/fatal';
import {IconNot} from '@sentry/icons/not';
import {IconTerminal} from '@sentry/icons/terminal';
import {IconWarning} from '@sentry/icons/warning';
import {AnimatePresence, motion, type MotionProps} from 'motion/react';

import {Tag} from '@sentry/scraps/badge';
import {Container, Flex, Grid, Stack} from '@sentry/scraps/layout';
import {StatusIndicator} from '@sentry/scraps/statusIndicator';
import {Text} from '@sentry/scraps/text';
import type {TagVariant} from '@sentry/scraps/theme';

import ProjectBadge from 'sentry/components/idBadge/projectBadge';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {ProjectList} from 'sentry/components/projectList';
import {TimeSince} from 'sentry/components/timeSince';
import {t, tct, tn} from 'sentry/locale';
import {useProjects} from 'sentry/utils/useProjects';

import {FirstIssueCard} from './firstIssueCard';
import type {AgenticProgressRun} from './types';

type AgenticProgressStageState = AgenticProgressRun['stages'][number];
type AgenticProgressStage = AgenticProgressStageState['stage'];
type AgenticProgressStageStatus = NonNullable<AgenticProgressStageState['status']>;

type StageLabels = {active: string; completed: string; pending: string};

// Each label follows the step's progress: imperative before it starts,
// present progressive while the agent works on it, and past tense once done.
const STAGE_LABELS: Record<AgenticProgressStage, StageLabels> = {
  connect_agent: {
    pending: t('Connect agent'),
    active: t('Connecting agent'),
    completed: t('Connected agent'),
  },
  connect_mcp: {
    pending: t('Connect agent'),
    active: t('Connecting agent'),
    completed: t('Connected agent'),
  },
  analyze_project: {
    pending: t('Analyze application'),
    active: t('Analyzing application'),
    completed: t('Analyzed application'),
  },
  create_project: {
    pending: t('Create project'),
    active: t('Creating project'),
    completed: t('Created project'),
  },
  instrument_app: {
    pending: t('Instrument app'),
    active: t('Instrumenting app'),
    completed: t('Instrumented app'),
  },
  plan_test_error: {
    pending: t('Plan test error'),
    active: t('Planning test error'),
    completed: t('Planned test error'),
  },
  send_verification_error: {
    pending: t('Send test error'),
    active: t('Sending test error'),
    completed: t('Sent test error'),
  },
  receive_verification_error: {
    pending: t('Confirm test error'),
    active: t('Confirming test error'),
    completed: t('Confirmed test error'),
  },
  prepare_production: {
    pending: t('Prepare for production'),
    active: t('Preparing for production'),
    completed: t('Prepared for production'),
  },
  check_stack_trace_quality: {
    pending: t('Check stack traces'),
    active: t('Checking stack traces'),
    completed: t('Checked stack traces'),
  },
};

// Skipped, bypassed and failed steps were not done by the agent, so they keep
// the imperative label and let the status tag explain what happened.
const STATUS_LABEL_TENSES: Record<AgenticProgressStageStatus, keyof StageLabels> = {
  active: 'active',
  waiting: 'active',
  completed: 'completed',
  skipped: 'pending',
  bypassed: 'pending',
  failed: 'pending',
};

function getStageLabel(stage: AgenticProgressStageState) {
  const tense = stage.status ? STATUS_LABEL_TENSES[stage.status] : 'pending';

  // Count the projects so the label agrees with the badges under the row.
  // A step that did not finish keeps the imperative label; its badges are the
  // projects the agent made before it stopped, and they still exist.
  if (stage.stage === 'create_project') {
    const projectCount = stage.extra?.projectSlugs.length ?? 0;
    if (projectCount > 1 && tense === 'active') {
      return tn('Creating %s project', 'Creating %s projects', projectCount);
    }
    if (projectCount > 1 && tense === 'completed') {
      return tn('Created %s project', 'Created %s projects', projectCount);
    }
  }

  return STAGE_LABELS[stage.stage][tense];
}

const STATUS_LABELS: Record<AgenticProgressStageStatus, string> = {
  active: t('In progress'),
  waiting: t('Check your agent'),
  completed: t('Done'),
  skipped: t('Skipped'),
  bypassed: t('Bypassed'),
  failed: t('Failed'),
};

const STATUS_VARIANTS = {
  active: 'info',
  waiting: 'info',
  completed: 'success',
  skipped: 'muted',
  bypassed: 'muted',
  failed: 'danger',
} as const satisfies Record<AgenticProgressStageStatus, TagVariant>;

function StageSymbol({status}: {status: AgenticProgressStageStatus | null}) {
  if (status === 'completed') {
    return <IconCircleCheckmark size="md" variant="success" />;
  }

  if (status === 'skipped') {
    return <IconNot size="md" variant="muted" />;
  }

  if (status === 'bypassed') {
    return <IconCircle size="md" variant="muted" />;
  }

  if (status === 'failed') {
    return <IconFatal size="md" variant="danger" />;
  }

  if (status === 'waiting') {
    return <IconTerminal size="md" variant="accent" />;
  }

  if (status === 'active') {
    return <ActiveLoadingIndicator mini size={16} />;
  }

  return <IconCircleDashed size="md" variant="muted" />;
}

const ActiveLoadingIndicator = styled(LoadingIndicator)`
  && {
    width: 16px;
    height: 16px;
    margin: 0;
  }

  && .scraps-spinner-ring {
    border-width: ${p => p.theme.border.xl} !important;
  }
`;

const MotionGrid = motion.create(Grid);
const MotionStack = motion.create(Stack);

const STAGE_LIST_STAGGER_TRANSITION: MotionProps['transition'] = {
  staggerChildren: 0.03,
  delayChildren: 0.04,
};

const STAGE_ITEM_VARIANTS: MotionProps['variants'] = {
  initial: {opacity: 0, y: 12},
  animate: {
    opacity: 1,
    y: 0,
    transition: {
      y: {type: 'spring', duration: 0.3, bounce: 0.35},
      opacity: {duration: 0.12, ease: 'easeOut'},
    },
  },
};
const MotionContainer = motion.create(Container);
const MotionTag = motion.create(Tag);
const MotionText = motion.create(Text);

// The negative margins counter ProgressItem's padding so the animated surface is
// full-bleed. Grid's tokenized margin props do not support negative spacing.
const MotionExtraContent = styled(MotionGrid)`
  min-height: 0;
  margin: 0 -${p => p.theme.space.lg} -${p => p.theme.space.lg};
`;

function ExtraContent({children}: {children: React.ReactNode}) {
  return (
    <MotionExtraContent
      initial={{height: 0}}
      animate={{height: 'auto'}}
      exit={{height: 0}}
      row="3"
      column="1 / -1"
      columns="subgrid"
      overflow="hidden"
    >
      <Grid
        column="1 / -1"
        columns="subgrid"
        marginTop="md"
        padding="md 0"
        background="secondary"
      >
        <Grid column="2 / 4" align="center">
          {children}
        </Grid>
      </Grid>
    </MotionExtraContent>
  );
}

function ProgressItem({
  extraContent,
  isLast,
  stage,
}: {
  isLast: boolean;
  stage: AgenticProgressStageState;
  extraContent?: React.ReactNode;
}) {
  const label = getStageLabel(stage);
  const variant =
    stage.status === 'active' || stage.status === 'waiting'
      ? 'primary'
      : stage.status
        ? STATUS_VARIANTS[stage.status]
        : 'muted';

  return (
    <MotionGrid
      variants={STAGE_ITEM_VARIANTS}
      columns="max-content minmax(0, 1fr) max-content"
      rows="auto auto auto"
      align="center"
      gap="0 md"
      padding="lg"
      borderBottomColor={isLast ? undefined : 'secondary'}
    >
      <Grid row="1" column="1" align="center" justify="center" alignSelf="center">
        <AnimatePresence initial={false}>
          <MotionGrid
            key={stage.status ?? 'pending'}
            initial={{scale: 1.1, opacity: 0}}
            animate={{scale: 1, opacity: 1}}
            exit={{scale: 0.9, opacity: 0}}
            align="center"
            justify="center"
            alignSelf="center"
            justifySelf="center"
            style={{gridArea: '1 / 1'}}
          >
            <StageSymbol status={stage.status} />
          </MotionGrid>
        </AnimatePresence>
      </Grid>
      <Grid row="1" column="2" align="center">
        <Text bold variant={variant}>
          {label}
        </Text>
      </Grid>
      <Grid row="1" column="3" align="center" justifyItems="end">
        {stage.status ? null : (
          <Tag
            aria-hidden="true"
            variant="muted"
            style={{gridArea: '1 / 1', visibility: 'hidden'}}
          >
            placeholder
          </Tag>
        )}
        <AnimatePresence initial={false}>
          {stage.status ? (
            <MotionTag
              key={stage.status}
              initial={{opacity: 0, y: -10}}
              animate={{opacity: 1, y: 0}}
              exit={{opacity: 0, y: 10}}
              style={{gridArea: '1 / 1', justifySelf: 'end'}}
              variant={STATUS_VARIANTS[stage.status]}
            >
              {STATUS_LABELS[stage.status]}
            </MotionTag>
          ) : null}
        </AnimatePresence>
      </Grid>
      <AnimatePresence initial={false}>
        {stage.eventNote ? (
          <MotionContainer
            key="note-container"
            initial={{height: 0}}
            animate={{height: 'auto'}}
            exit={{height: 0}}
            transition={{duration: 0.15}}
            row="2"
            column="2 / 4"
            overflow="hidden"
          >
            <Grid paddingTop="xs">
              <AnimatePresence initial={false}>
                <MotionText
                  key={stage.eventNote}
                  initial={{opacity: 0, y: -10}}
                  animate={{opacity: 1, y: 0}}
                  exit={{opacity: 0, y: 10}}
                  style={{gridArea: '1 / 1'}}
                  align="left"
                  size="sm"
                  variant="muted"
                  density="comfortable"
                >
                  {stage.eventNote}
                </MotionText>
              </AnimatePresence>
            </Grid>
          </MotionContainer>
        ) : null}
      </AnimatePresence>
      <AnimatePresence initial={false}>
        {extraContent ? (
          <ExtraContent key="extra-content">{extraContent}</ExtraContent>
        ) : null}
      </AnimatePresence>
    </MotionGrid>
  );
}

export function AgenticProgressList({
  extraContentByStage,
  header,
  stages,
}: {
  stages: AgenticProgressStageState[];
  extraContentByStage?: Partial<Record<AgenticProgressStage, React.ReactNode>>;
  header?: React.ReactNode;
}) {
  const [hasEntered, setHasEntered] = useState(false);
  useEffect(() => {
    // oxlint-disable-next-line react/set-state-in-effect
    setHasEntered(true);
  }, []);

  return (
    <MotionStack
      width="100%"
      background="primary"
      borderColor="primary"
      radius="xl"
      overflow="hidden"
      gap="0"
      style={{borderBottomWidth: 2}}
      initial="initial"
      animate={hasEntered ? 'animate' : 'initial'}
      transition={STAGE_LIST_STAGGER_TRANSITION}
    >
      {header ? (
        <Container padding="xl" borderBottomColor="primary">
          {header}
        </Container>
      ) : null}
      {stages.map((stage, index) => (
        <ProgressItem
          key={stage.stage}
          stage={stage}
          isLast={index === stages.length - 1}
          extraContent={extraContentByStage?.[stage.stage]}
        />
      ))}
    </MotionStack>
  );
}

function AgenticProgressLastUpdate({
  action,
  updatedAt,
}: {
  action: React.ReactNode;
  updatedAt: string;
}) {
  return (
    <Flex align="center" justify="between" gap="md" padding="0 lg">
      <Flex align="center" gap="sm">
        <StatusIndicator variant="accent" />
        <Text size="sm" variant="muted">
          {tct('Last update [time]', {
            time: (
              <TimeSince
                date={updatedAt}
                disabledAbsoluteTooltip
                liveUpdateInterval="second"
              />
            ),
          })}
        </Text>
      </Flex>
      {action}
    </Flex>
  );
}

function AgenticProgressSummary({
  projectSlugs,
  remainingStep,
}: {
  projectSlugs: string[];
  /** What the user still has to do after the agent finished, from its final note. */
  remainingStep: string | null;
}) {
  const {projects} = useProjects({slugs: projectSlugs});
  const soleProjectSlug = projectSlugs.length === 1 ? projectSlugs[0] : undefined;
  const soleProject = soleProjectSlug
    ? (projects.find(project => project.slug === soleProjectSlug) ?? {
        slug: soleProjectSlug,
      })
    : undefined;

  return (
    <Stack
      width="100%"
      background="primary"
      borderColor="primary"
      radius="xl"
      padding="xl"
      gap="md"
    >
      <Flex gap="md" align="center" justify="between">
        <Flex align="center" gap="md">
          {remainingStep ? (
            <IconWarning size="md" variant="warning" />
          ) : (
            <IconCircleCheckmark size="md" variant="success" />
          )}
          <Text bold>{remainingStep ? t('One step left') : t('Setup complete')}</Text>
        </Flex>
        {soleProject ? (
          <ProjectBadge project={soleProject} avatarSize={16} disableLink />
        ) : projectSlugs.length ? (
          <CreatedProjects projectSlugs={projectSlugs} />
        ) : null}
      </Flex>
      {remainingStep ? <Text variant="muted">{remainingStep}</Text> : null}
    </Stack>
  );
}

function CreatedProjects({projectSlugs}: {projectSlugs: string[]}) {
  return (
    <Grid columns="max-content max-content" align="center" gap="md">
      <Text size="sm" variant="muted">
        {tn('Created %s project', 'Created %s projects', projectSlugs.length)}
      </Text>
      <ProjectList projectSlugs={projectSlugs} maxVisibleProjects={3} />
    </Grid>
  );
}

function CreatedProjectBadges({projectSlugs}: {projectSlugs: string[]}) {
  const {projects} = useProjects({slugs: projectSlugs});

  return (
    <Flex wrap="wrap" align="center" gap="sm lg">
      {projectSlugs.map(slug => (
        <ProjectBadge
          key={slug}
          project={projects.find(project => project.slug === slug) ?? {slug}}
          avatarSize={16}
          disableLink
        />
      ))}
    </Flex>
  );
}

export function AgenticProgress({
  run,
  issueLinkReferrer = 'onboarding-agentic-first-issue',
  metaAction,
}: {
  run: AgenticProgressRun;
  issueLinkReferrer?: string;
  /** Rendered at the end of the row under the progress list. */
  metaAction?: React.ReactNode;
}) {
  const createProjectStage = run.stages.find(stage => stage.stage === 'create_project');
  const projectSlugs = createProjectStage?.extra?.projectSlugs ?? [];
  const verificationStage = run.stages.find(
    stage => stage.stage === 'receive_verification_error'
  );
  const firstIssueId = verificationStage?.extra?.issueIds?.[0];
  const isComplete = run.runStatus === 'completed';
  // A run can complete with its final stage waiting when the agent left the user a
  // step, such as adding an auth token to CI. Its note says what the step is.
  const stackTraceStage = run.stages.find(
    stage => stage.stage === 'check_stack_trace_quality'
  );
  const remainingStep =
    stackTraceStage?.status === 'waiting' ? stackTraceStage.eventNote : null;

  return (
    <Stack width="100%" gap="md">
      <AnimatePresence initial={false} mode="popLayout">
        {isComplete ? (
          <MotionContainer
            key="summary"
            width="100%"
            initial={{opacity: 0}}
            animate={{opacity: 1}}
            exit={{opacity: 0}}
          >
            <AgenticProgressSummary
              projectSlugs={projectSlugs}
              remainingStep={remainingStep}
            />
          </MotionContainer>
        ) : (
          <MotionContainer
            key="list"
            width="100%"
            initial={{opacity: 0}}
            animate={{opacity: 1}}
            exit={{opacity: 0}}
          >
            <AgenticProgressList
              stages={run.stages}
              extraContentByStage={
                projectSlugs.length
                  ? {create_project: <CreatedProjectBadges projectSlugs={projectSlugs} />}
                  : undefined
              }
            />
          </MotionContainer>
        )}
      </AnimatePresence>
      {isComplete && firstIssueId ? (
        <MotionContainer
          width="100%"
          initial={{opacity: 0, y: 8}}
          animate={{opacity: 1, y: 0}}
          transition={{delay: 0.15, duration: 0.25, ease: 'easeOut'}}
        >
          <FirstIssueCard issueId={firstIssueId} referrer={issueLinkReferrer} />
        </MotionContainer>
      ) : null}
      {isComplete ? null : (
        <AgenticProgressLastUpdate action={metaAction} updatedAt={run.updatedAt} />
      )}
    </Stack>
  );
}
