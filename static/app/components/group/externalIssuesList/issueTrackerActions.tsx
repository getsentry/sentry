import styled from '@emotion/styled';
import {IconAdd} from '@sentry/icons/add';

import {Button} from '@sentry/scraps/button';
import {DropdownMenu, type MenuItemProps} from '@sentry/scraps/dropdownMenu';
import {Flex} from '@sentry/scraps/layout';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {Text} from '@sentry/scraps/text';

import {
  IssueSidebarButton,
  IssueSidebarDropdownButton,
} from 'sentry/components/group/issueSidebarButton';
import {t} from 'sentry/locale';
import {trackAnalytics} from 'sentry/utils/analytics';
import {useOrganization} from 'sentry/utils/useOrganization';

import type {ExternalIssueAction, ExternalIssueIntegration} from './hooks/types';

const ISSUE_TRACKER_MENU_MAX_HEIGHT = 300;

interface IssueTrackerActionDropdownProps {
  integrations: ExternalIssueIntegration[];
  fullWidth?: boolean;
  isLoading?: boolean;
}

interface IssueTrackerActionMenuLabel {
  label: React.ReactNode;
  textValue: string;
  details?: React.ReactNode;
}

function getIssueTrackerActionMenuLabel({
  action,
  integrationDisplayName,
}: {
  action: ExternalIssueAction;
  integrationDisplayName: string;
}): IssueTrackerActionMenuLabel {
  // If there's no subtext or subtext matches name, just show name
  if (!action.nameSubText || action.nameSubText === action.name) {
    return {
      label: (
        <Text as="span" bold>
          {action.name}
        </Text>
      ),
      textValue: action.name,
    };
  }

  // If action name matches integration name, just show subtext
  if (action.name === integrationDisplayName) {
    return {
      label: (
        <Text as="span" bold>
          {action.nameSubText}
        </Text>
      ),
      textValue: `${action.name} ${action.nameSubText}`,
    };
  }

  // Otherwise show both name and subtext
  return {
    label: (
      <Text as="span" bold>
        {action.name}
      </Text>
    ),
    details: (
      <Text as="span" variant="muted">
        {action.nameSubText}
      </Text>
    ),
    textValue: `${action.name} ${action.nameSubText}`,
  };
}

function getIssueTrackerActionAvailability(
  integration: ExternalIssueIntegration,
  action: ExternalIssueAction
) {
  const isDisabled = Boolean(integration.disabled || action.disabled);
  const tooltipTitle = isDisabled
    ? (integration.disabledText ?? action.disabledText)
    : undefined;

  return {isDisabled, tooltipTitle};
}

export function IssueTrackerActionDropdown({
  fullWidth,
  integrations,
  isLoading,
}: IssueTrackerActionDropdownProps) {
  const organization = useOrganization();
  const issueTrackerActionLabel = t('Link issue');

  if (isLoading || integrations.length === 0) {
    return null;
  }

  const issueTrackerActionGroups = integrations.map(integration => ({
    integration,
    actions: integration.actions.map(action => {
      const {details, label, textValue} =
        integration.actions.length === 1
          ? {
              label: (
                <Text as="span" bold>
                  {integration.displayName}
                </Text>
              ),
              textValue: integration.displayName,
            }
          : getIssueTrackerActionMenuLabel({
              action,
              integrationDisplayName: integration.displayName,
            });
      const {isDisabled, tooltipTitle} = getIssueTrackerActionAvailability(
        integration,
        action
      );
      const onAction = () => {
        action.onClick();
        trackAnalytics('feedback.details-integration-issue-clicked', {
          organization,
          integration_key: integration.key,
        });
      };

      return {
        action,
        details:
          integration.actions.length === 1 && action.nameSubText ? (
            <Text as="span" variant="muted">
              {action.nameSubText}
            </Text>
          ) : (
            details
          ),
        integration,
        isDisabled,
        label,
        onAction,
        textValue,
        tooltipTitle,
      };
    }),
  }));
  const issueTrackerActions = issueTrackerActionGroups.flatMap(group => group.actions);

  if (issueTrackerActions.length === 1) {
    const {isDisabled, onAction, tooltipTitle} = issueTrackerActions[0]!;

    const ButtonComponent = fullWidth ? IssueSidebarButton : Button;

    return (
      <ButtonComponent
        disabled={isDisabled}
        icon={<HeaderIssueTrackerIcon />}
        onClick={onAction}
        size="zero"
        tooltipProps={{title: tooltipTitle}}
        variant="transparent"
      >
        {issueTrackerActionLabel}
      </ButtonComponent>
    );
  }

  return (
    <DropdownMenu
      maxHeight={ISSUE_TRACKER_MENU_MAX_HEIGHT}
      trigger={(triggerProps, isOpen) => {
        const DropdownButtonComponent = fullWidth
          ? IssueSidebarDropdownButton
          : OverlayTrigger.Button;

        return (
          <DropdownButtonComponent
            {...triggerProps}
            isOpen={isOpen}
            icon={<HeaderIssueTrackerIcon />}
            showChevron={false}
            size="zero"
            variant="transparent"
          >
            {issueTrackerActionLabel}
          </DropdownButtonComponent>
        );
      }}
      items={issueTrackerActionGroups.map<MenuItemProps>(({integration, actions}) => ({
        key: integration.key,
        children: actions.map(
          ({action, details, isDisabled, label, onAction, textValue, tooltipTitle}) => {
            const itemDetails = isDisabled ? tooltipTitle : details;

            return {
              key: `${integration.key}-${action.id}`,
              label,
              textValue,
              details: itemDetails,
              leadingItems: (
                <Flex
                  as="span"
                  display="inline-flex"
                  justify="center"
                  align="center"
                  flexShrink={0}
                  width="14px"
                  height="14px"
                  // Line the icon up with the label when a details line
                  // makes the row taller; single-line rows are already aligned.
                  style={itemDetails ? {transform: 'translateY(3px)'} : undefined}
                >
                  {integration.displayIcon}
                </Flex>
              ),
              disabled: isDisabled,
              onAction,
            };
          }
        ),
      }))}
    />
  );
}

const HeaderIssueTrackerIcon = styled(IconAdd)`
  transform: translateY(0);
`;
