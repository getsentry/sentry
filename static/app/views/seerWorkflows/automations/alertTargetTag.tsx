import {IconMail} from '@sentry/icons/mail';

import {Tag} from '@sentry/scraps/badge';

import {PluginIcon} from 'sentry/icons/pluginIcon';
import {ActionType} from 'sentry/types/workflowEngine/actions';

export type AlertTarget = {label: string; type: ActionType};

export function AlertTargetTag({target}: {target: AlertTarget}) {
  return (
    <Tag
      variant="muted"
      icon={
        target.type === ActionType.EMAIL ? (
          <IconMail />
        ) : (
          <PluginIcon
            pluginId={
              target.type === ActionType.SLACK_STAGING ? ActionType.SLACK : target.type
            }
            size={14}
          />
        )
      }
    >
      {target.label}
    </Tag>
  );
}
