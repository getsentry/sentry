import {Fragment} from 'react';

import {Tag, type TagProps} from '@sentry/scraps/badge';
import {Container, Flex} from '@sentry/scraps/layout';
import {Tooltip} from '@sentry/scraps/tooltip';

import {ErrorBoundary} from 'sentry/components/errorBoundary';
import {Panel} from 'sentry/components/panels/panel';
import {PanelHeader} from 'sentry/components/panels/panelHeader';

import type {
  AdminConfirmOptions,
  AdminConfirmParams,
} from 'admin/components/adminConfirmationModal';
import {DropdownActions} from 'admin/components/dropdownActions';
import {PageHeader} from 'admin/components/pageHeader';

type BaseActionItem = {
  key: string;
  /**
   * Name of the action
   */
  name: string;
  /**
   * Is the action disabled?
   */
  disabled?: boolean;
  /**
   * The reason that the action is disabled
   */
  disabledReason?: string;
  /**
   * Help text under the action
   */
  help?: string;
  /**
   * If set to false will hide the item from the menu
   */
  visible?: boolean;
};

export type ActionItem = BaseActionItem &
  (
    | {
        /**
         * Runs as soon as the action is selected
         */
        onAction: () => void;
        confirmModalOpts?: never;
        onConfirm?: never;
      }
    | {
        /**
         * Runs after the action is confirmed in the admin confirm modal, which
         * defaults to the action's name and help
         */
        onConfirm: (params: AdminConfirmParams) => void;
        /**
         * Overrides for the admin confirm modal
         */
        confirmModalOpts?: Omit<AdminConfirmOptions, 'onConfirm'>;
        onAction?: never;
      }
  );

export type BadgeItem = {
  name: string;
  /**
   * A tooltip rendered on the badge
   */
  help?: string | null;
  /**
   * Tag type
   */
  level?: TagProps['variant'];
  /**
   * If set to false will hide the badge
   */
  visible?: boolean;
};

type SectionItem = {
  content: React.ReactElement;
  /**
   * Adds a heading to the panel. Does nothing when noPanel is set.
   */
  name?: string;
  /**
   * Disables padding within the panel
   */
  noPadding?: boolean;
  /**
   * Does not contain the section within a panel.
   *
   * Note that the name and padding will not be respected, as the content will
   * just be rendered
   */
  noPanel?: boolean;
  /**
   * If set to false will hide the section
   */
  visible?: boolean;
};

type Props = {
  /**
   * The name of the specific item we're looking at details of.
   */
  name: string;
  /**
   * The "parent" name of the details view. If you were looking at a specific
   * customer this would probably be "Customers"
   */
  rootName: string;
  /**
   * List of actions available on this view.
   */
  actions?: ActionItem[];
  /**
   * List of badges to display next to the title
   */
  badges?: BadgeItem[];
  children?: React.ReactNode;
  /**
   * Breadcrumbs between the root and name in the details page title
   */
  crumbs?: React.ReactNode[];
  /**
   * List of sections to show. This is the primary content of the page
   */
  sections?: SectionItem[];
};

export function DetailsPage({
  rootName,
  name,
  crumbs = [],
  actions = [],
  badges = [],
  sections = [],
  children,
}: Props) {
  return (
    <Fragment>
      <PageHeader
        title={rootName}
        breadcrumbs={[
          ...crumbs,
          <Flex gap="md" key="page">
            {name}
            {badges
              .filter(badge => badge.visible !== false)
              .map(badge => (
                <Tooltip key={badge.name} disabled={!badge.help} title={badge.help}>
                  <Tag variant={badge.level ?? 'muted'}>{badge.name}</Tag>
                </Tooltip>
              ))}
          </Flex>,
        ]}
      >
        {actions.some(a => a.visible !== false) && (
          <DropdownActions actions={actions} label={`${rootName} Actions`} />
        )}
      </PageHeader>

      {sections.map((section, i) => (
        <DetailsPageSection key={section.name ?? i} {...section}>
          {section.content}
        </DetailsPageSection>
      ))}
      {children}
    </Fragment>
  );
}

function DetailsPageSection({
  children,
  name,
  noPadding,
  noPanel,
  visible,
}: Omit<SectionItem, 'content'> & {children: React.ReactNode}) {
  if (visible === false) {
    return null;
  }
  if (noPanel) {
    return <Fragment>{children}</Fragment>;
  }
  return (
    <Panel>
      {name && <PanelHeader>{name}</PanelHeader>}
      <ErrorBoundary>
        <Container padding={noPadding ? undefined : 'xl'}>{children}</Container>
      </ErrorBoundary>
    </Panel>
  );
}

DetailsPage.Section = DetailsPageSection;
