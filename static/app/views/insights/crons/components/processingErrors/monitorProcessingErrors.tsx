import {useState} from 'react';
import styled from '@emotion/styled';
import {IconChevron} from '@sentry/icons/chevron';
import {IconClose} from '@sentry/icons/close';
import moment from 'moment-timezone';

import {Alert} from '@sentry/scraps/alert';
import {Tag} from '@sentry/scraps/badge';
import {Button} from '@sentry/scraps/button';
import {openConfirmModal} from '@sentry/scraps/confirm';
import {DateTime} from '@sentry/scraps/dateTime';
import {Flex} from '@sentry/scraps/layout';

import {Hovercard} from 'sentry/components/hovercard';
import ProjectBadge from 'sentry/components/idBadge/projectBadge';
import {List} from 'sentry/components/list';
import {ListItem} from 'sentry/components/list/listItem';
import {StructuredEventData} from 'sentry/components/structuredEventData';
import {t, tct, tn} from 'sentry/locale';
import {useProjects} from 'sentry/utils/useProjects';
import type {
  CheckInPayload,
  CheckinProcessingError,
  ProcessingErrorType,
} from 'sentry/views/insights/crons/types';

import {ProcessingErrorItem} from './processingErrorItem';
import {ProcessingErrorTitle} from './processingErrorTitle';

function CheckinTooltip({checkin}: {checkin: CheckInPayload}) {
  // The backend serializes the Kafka timestamp as UTC without an offset.
  const checkinDate = moment.utc(checkin.ts).toDate();
  return (
    <StyledHovercard
      skipWrapper
      showUnderline
      position="bottom"
      header={tct('Check-in on [datetime]', {datetime: <DateTime date={checkinDate} />})}
      body={
        // Prevent clicks inside the hovercard from closing the expandable alert
        <div onClick={e => e.stopPropagation()}>
          <StyledStructuredEventData
            data={checkin.payload}
            maxDefaultDepth={3}
            withAnnotatedText
            forceDefaultExpand
            initialExpandedPaths={['$']}
          />
        </div>
      }
    >
      {t('check-in')}
    </StyledHovercard>
  );
}

export function MonitorProcessingErrors({
  checkinErrors,
  children,
  onDismiss,
}: {
  checkinErrors: CheckinProcessingError[];
  children: React.ReactNode;
  onDismiss?: (errortype: ProcessingErrorType, projectId: string) => void;
}) {
  const {projects} = useProjects();

  const flattenedErrors = checkinErrors.flatMap(({errors, checkin}) =>
    errors.map(error => ({error, checkin}))
  );

  const errorsByProject = Object.groupBy(
    flattenedErrors,
    ({checkin}) => checkin.message.project_id
  );
  const errorsByProjectByType = Object.fromEntries(
    Object.entries(errorsByProject).map(([projectId, projectErrors]) => [
      projectId,
      Object.groupBy(projectErrors ?? [], ({error}) => error.type),
    ])
  );

  const showingMultipleProjects = Object.keys(errorsByProjectByType).length > 1;
  const [expanded, setExpanded] = useState('');
  const accordionErrors = Object.entries(errorsByProjectByType).map(
    ([projectId, errorsByType]) => {
      const project = projects.find(({id}) => id === projectId);
      const projectEntries = Object.values(errorsByType).map((group, index) => {
        const errors = group ?? [];
        const isExpanded = expanded === `${projectId}:${index}`;
        const errortype = errors[0]!.error.type;
        return (
          <ErrorGroup key={index}>
            <Flex gap="md">
              <Tag variant="danger">{errors.length}x</Tag>
              <ProcessingErrorTitle type={errortype} />
              <Flex gap="xs">
                <Button
                  icon={<IconChevron size="xs" direction={isExpanded ? 'up' : 'down'} />}
                  aria-label={isExpanded ? t('Collapse') : t('Expand')}
                  aria-expanded={isExpanded}
                  size="zero"
                  variant="transparent"
                  onClick={() => setExpanded(isExpanded ? '' : `${projectId}:${index}`)}
                />
                {onDismiss && (
                  <DismissButton
                    icon={<IconClose size="xs" />}
                    aria-label={t('Dismiss Errors')}
                    size="zero"
                    tooltipProps={{title: t('Dismiss Errors')}}
                    variant="transparent"
                    onClick={() =>
                      openConfirmModal({
                        header: t('Dismiss'),
                        message: tn(
                          'Are you sure you want to dismiss this error?',
                          'Are you sure you want to dismiss these %s errors?',
                          errors.length
                        ),
                        onConfirm: () => onDismiss(errortype, projectId),
                      })
                    }
                  />
                )}
              </Flex>
            </Flex>
            {isExpanded && (
              <List symbol="bullet">
                {errors.map(({error, checkin}, errorIndex) => (
                  <ListItem key={errorIndex}>
                    <ProcessingErrorItem
                      error={error}
                      checkinTooltip={<CheckinTooltip checkin={checkin} />}
                    />
                  </ListItem>
                ))}
              </List>
            )}
          </ErrorGroup>
        );
      });

      return showingMultipleProjects ? (
        <ErrorsList key={projectId}>
          {project ? (
            <StyledProjectBadge avatarSize={16} project={project} disableLink />
          ) : (
            tct('Project [projectId]', {projectId})
          )}
          {projectEntries}
        </ErrorsList>
      ) : (
        projectEntries
      );
    }
  );

  return (
    <ScrollableAlert
      variant="danger"
      expand={
        showingMultipleProjects ? (
          <ProjectGroupsList>{accordionErrors}</ProjectGroupsList>
        ) : (
          <ErrorsList>{accordionErrors}</ErrorsList>
        )
      }
    >
      {children}
    </ScrollableAlert>
  );
}

const ErrorsList = styled('div')`
  display: flex;
  flex-direction: column;
  gap: ${p => p.theme.space.md};
`;

const ProjectGroupsList = styled(ErrorsList)`
  gap: ${p => p.theme.space.lg};
`;

const ErrorGroup = styled('div')`
  display: Flex;
  flex-direction: column;
  gap: ${p => p.theme.space.xs};
`;

const DismissButton = styled(Button)`
  opacity: 0;

  ${ErrorGroup}:hover & {
    opacity: 1;
  }
`;

const ScrollableAlert = styled(Alert)`
  max-height: 400px;
  overflow-y: auto;
`;

const StyledHovercard = styled(Hovercard)`
  width: 600px;
`;

const StyledStructuredEventData = styled(StructuredEventData)`
  margin: 0;
`;

const StyledProjectBadge = styled(ProjectBadge)`
  font-weight: ${p => p.theme.font.weight.sans.medium};
`;
