import {Alert, type AlertProps} from '@sentry/scraps/alert';

import {Access} from 'sentry/components/acl/access';
import type {Scope} from 'sentry/constants/scopes';
import {t} from 'sentry/locale';
import type {Team} from 'sentry/types/organization';
import type {Project} from 'sentry/types/project';

interface ProjectPermissionAlertProps extends Omit<AlertProps, 'variant'> {
  access?: Scope[];
  project?: Project;
  team?: Team;
}

export function ProjectPermissionAlert({
  access = ['project:write'],
  project,
  team,
  ...props
}: ProjectPermissionAlertProps) {
  return (
    <Access access={access} project={project} team={team}>
      {({hasAccess}) =>
        !hasAccess && (
          <Alert.Container>
            <Alert data-test-id="project-permission-alert" variant="warning" {...props}>
              {t(
                'These settings can only be edited by users with the organization-level owner, manager, or team-level admin roles.'
              )}
            </Alert>
          </Alert.Container>
        )
      }
    </Access>
  );
}
