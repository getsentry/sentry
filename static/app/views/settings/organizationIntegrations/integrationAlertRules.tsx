import styled from '@emotion/styled';

import {LinkButton} from '@sentry/scraps/button';

import {EmptyMessage} from 'sentry/components/emptyMessage';
import ProjectBadge from 'sentry/components/idBadge/projectBadge';
import {Panel} from 'sentry/components/panels/panel';
import {PanelBody} from 'sentry/components/panels/panelBody';
import {PanelHeader} from 'sentry/components/panels/panelHeader';
import {PanelItem} from 'sentry/components/panels/panelItem';
import {t} from 'sentry/locale';
import {makeAutomationCreatePathname} from 'sentry/utils/url/automationPathnames';
import * as qs from 'sentry/utils/url/qs';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useProjects} from 'sentry/utils/useProjects';

export function IntegrationAlertRules() {
  const organization = useOrganization();
  const {projects} = useProjects();
  return (
    <Panel>
      <PanelHeader>{t('Project Configuration')}</PanelHeader>
      <PanelBody>
        {projects.length === 0 && (
          <EmptyMessage size="lg">
            {t('You have no projects to add Alert Rules to')}
          </EmptyMessage>
        )}
        {projects.map(project => (
          <ProjectItem key={project.slug}>
            <ProjectBadge project={project} avatarSize={16} />
            <LinkButton
              to={{
                pathname: makeAutomationCreatePathname(organization.slug),
                search: qs.stringifySearch({project: project.id}),
              }}
              size="xs"
            >
              {t('Add Alert Rule')}
            </LinkButton>
          </ProjectItem>
        ))}
      </PanelBody>
    </Panel>
  );
}

const ProjectItem = styled(PanelItem)`
  align-items: center;
  justify-content: space-between;
`;
