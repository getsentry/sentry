import {Fragment} from 'react';
import {IconMail} from '@sentry/icons/mail';

import {Tag} from '@sentry/scraps/badge';
import {Flex} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {PluginIcon} from 'sentry/icons/pluginIcon';
import {ActionType} from 'sentry/types/workflowEngine/actions';

export type AlertTarget = {label: string; type: ActionType};

export function AlertTargetTag({target, detail}: {target: AlertTarget; detail?: string}) {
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
      {detail ? (
        <Fragment>
          <Flex as="span" minWidth={0}>
            <Text
              as="span"
              size="xs"
              variant="muted"
              ellipsis
              trim={false}
              title={detail}
            >
              {detail}
            </Text>
          </Flex>
          <Flex as="span" minWidth={0}>
            <Text as="span" size="sm" bold ellipsis trim={false} title={target.label}>
              {target.label}
            </Text>
          </Flex>
        </Fragment>
      ) : (
        target.label
      )}
    </Tag>
  );
}
