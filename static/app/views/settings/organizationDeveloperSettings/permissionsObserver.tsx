import {Fragment, useRef, useState} from 'react';
import styled from '@emotion/styled';
import {useDisclosure} from '@react-aria/disclosure';
import {usePress} from '@react-aria/interactions';
import {useDisclosureState} from '@react-stately/disclosure';
import {IconChevron} from '@sentry/icons/chevron';

import {Alert} from '@sentry/scraps/alert';
import {useStore, withFieldGroup} from '@sentry/scraps/form';
import {Container, Flex} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {Panel} from 'sentry/components/panels/panel';
import {PanelBody} from 'sentry/components/panels/panelBody';
import {PanelHeader} from 'sentry/components/panels/panelHeader';
import {CONTINUOUS_INTEGRATION_SENTRY_APP_PERMISSION} from 'sentry/constants';
import {t} from 'sentry/locale';
import type {Permissions} from 'sentry/types/integrations';
import {toResourcePermissions} from 'sentry/utils/consolidatedScopes';

import type {WebhookSubscription} from './constants';
import {PermissionSelection, permissionStateToList} from './permissionSelection';
import {Subscriptions} from './resourceSubscriptions';

function isElevating(
  permissions: Permissions,
  continuousIntegration: boolean,
  savedScopes: string[]
) {
  const saved = new Set(
    permissionStateToList(
      toResourcePermissions(savedScopes),
      savedScopes.includes(CONTINUOUS_INTEGRATION_SENTRY_APP_PERMISSION.scope)
    )
  );
  return permissionStateToList(permissions, continuousIntegration).some(
    scope => !saved.has(scope)
  );
}

const NO_EVENTS: WebhookSubscription[] = [];

const defaultProps: {
  appPublished?: boolean;
  collapsePanels?: boolean;
  /**
   * Scopes of a saved app. Used to warn when the selection raises its privileges.
   */
  savedScopes?: string[];
} = {};

export const PermissionsObserver = withFieldGroup({
  defaultValues: {
    permissions: toResourcePermissions([]),
    continuousIntegration: false,
    events: NO_EVENTS,
  },
  props: defaultProps,
  render: function PermissionsObserverGroup({
    group,
    appPublished = false,
    collapsePanels = false,
    savedScopes,
  }) {
    const permissions = useStore(group.store, state => state.values.permissions);
    const continuousIntegration = useStore(
      group.store,
      state => state.values.continuousIntegration
    );
    const events = useStore(group.store, state => state.values.events);
    // Server errors land on these fields; a collapsed panel would hide them.
    const hasPermissionErrors = useStore(group.form.store, state => {
      const permissionsName = group.getFormFieldName('permissions');
      const continuousIntegrationName = group.getFormFieldName('continuousIntegration');
      return Object.entries(state.fieldMeta).some(
        ([name, meta]) =>
          (name === continuousIntegrationName ||
            name.startsWith(`${permissionsName}.`)) &&
          !!meta?.errors.length
      );
    });

    const permissionsContent = (
      <Fragment>
        <PermissionSelection
          form={group}
          fields={{permissions: 'permissions'}}
          appPublished={appPublished}
        />
        <group.AppField name="continuousIntegration">
          {field => (
            <Container padding="xl">
              <field.Checkbox
                checked={field.state.value}
                onChange={field.handleChange}
                label={CONTINUOUS_INTEGRATION_SENTRY_APP_PERMISSION.label}
                hintText={CONTINUOUS_INTEGRATION_SENTRY_APP_PERMISSION.help}
                disabled={
                  appPublished &&
                  t('Cannot update permissions on a published integration')
                }
              />
            </Container>
          )}
        </group.AppField>
        {savedScopes && isElevating(permissions, continuousIntegration, savedScopes) && (
          <Alert.Container>
            <Alert variant="warning">
              {t(
                'You are going to increase privileges for this integration. Organization members who already had access to the Client Secret may gain extra permissions due to this change. If this is not what you are expecting, consider rotating the Client Secret below.'
              )}
            </Alert>
          </Alert.Container>
        )}
      </Fragment>
    );

    const webhooksContent = (
      <Subscriptions
        permissions={permissions}
        events={events}
        onChange={nextEvents => group.setFieldValue('events', nextEvents)}
      />
    );

    if (collapsePanels) {
      return (
        <Fragment>
          <CollapsiblePanel title={t('Permissions')} forceExpanded={hasPermissionErrors}>
            {permissionsContent}
          </CollapsiblePanel>
          <CollapsiblePanel title={t('Webhooks')}>{webhooksContent}</CollapsiblePanel>
        </Fragment>
      );
    }

    return (
      <Fragment>
        <Panel>
          <PanelHeader>{t('Permissions')}</PanelHeader>
          <PanelBody>{permissionsContent}</PanelBody>
        </Panel>
        <Panel>
          <PanelHeader>{t('Webhooks')}</PanelHeader>
          <PanelBody>{webhooksContent}</PanelBody>
        </Panel>
      </Fragment>
    );
  },
});

type CollapsiblePanelProps = {
  children: React.ReactNode;
  title: string;
  forceExpanded?: boolean;
};

/**
 * A disclosure that preserves the dimensions and typography of adjacent Panel headers.
 * The core Disclosure uses a different title and content layout.
 */
function CollapsiblePanel({
  children,
  title,
  forceExpanded = false,
}: CollapsiblePanelProps) {
  const panelRef = useRef<HTMLDivElement>(null);
  const [isExpandedByUser, setIsExpandedByUser] = useState(false);
  const isExpanded = forceExpanded || isExpandedByUser;
  const disclosureProps = {isExpanded, onExpandedChange: setIsExpandedByUser};
  const state = useDisclosureState(disclosureProps);
  const {buttonProps, panelProps} = useDisclosure(disclosureProps, state, panelRef);
  const {pressProps} = usePress(buttonProps);

  return (
    <Panel>
      <CollapsiblePanelHeader type="button" {...pressProps}>
        <Flex as="span" align="center" gap="md">
          <IconChevron direction={state.isExpanded ? 'down' : 'right'} size="xs" />
          <Text bold uppercase density="compressed" size="sm" variant="inherit">
            {title}
          </Text>
        </Flex>
      </CollapsiblePanelHeader>
      <PanelBody ref={panelRef} {...panelProps}>
        {children}
      </PanelBody>
    </Panel>
  );
}

const CollapsiblePanelHeader = styled('button')`
  display: flex;
  align-items: center;
  justify-content: flex-start;
  width: 100%;
  appearance: none;
  padding: ${p => p.theme.space.xl};
  color: ${p => p.theme.tokens.content.primary};
  background: ${p => p.theme.tokens.background.secondary};
  border: 0;
  border-bottom: 1px solid ${p => p.theme.tokens.border.primary};
  border-radius: calc(${p => p.theme.radius.md} + 1px)
    calc(${p => p.theme.radius.md} + 1px) 0 0;
  position: relative;
  cursor: pointer;
  text-align: left;

  &:hover {
    background: ${p => p.theme.tokens.interactive.transparent.neutral.background.hover};
  }

  &:active {
    background: ${p => p.theme.tokens.interactive.transparent.neutral.background.active};
  }

  &:focus-visible {
    ${p => p.theme.focusRing()};
    outline-offset: -2px;
  }

  &[aria-expanded='false'] {
    border-bottom: 0;
    border-radius: calc(${p => p.theme.radius.md} + 1px);
  }
`;
