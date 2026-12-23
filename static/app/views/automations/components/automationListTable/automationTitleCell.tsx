import {TitleCell} from 'sentry/components/workflowEngine/gridCell/titleCell';
import type {Automation} from 'sentry/types/workflowEngine/automations';
import {makeAutomationDetailsPathname} from 'sentry/utils/url/automationPathnames';
import {useOrganization} from 'sentry/utils/useOrganization';
import {getAutomationActionsWarning} from 'sentry/views/automations/hooks/utils';

interface Props {
  automation: Automation;
  openInNewTab?: boolean;
}

export function AutomationTitleCell({automation, openInNewTab}: Props) {
  const organization = useOrganization();

  const warning = getAutomationActionsWarning(automation);

  return (
    <TitleCell
      name={automation.name}
      link={makeAutomationDetailsPathname(organization.slug, automation.id)}
      disabled={!automation.enabled}
      warning={warning}
      openInNewTab={openInNewTab}
    />
  );
}
