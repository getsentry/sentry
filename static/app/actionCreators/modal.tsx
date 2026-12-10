import {
  openModal,
  closeModal,
  type ModalOptions,
  type ModalRenderProps,
} from '@sentry/scraps/modal';
import type {Theme} from '@sentry/scraps/theme';

import type {
  CommandPaletteState,
  CommandPaletteDispatch,
} from 'sentry/components/commandPalette/ui/commandPaletteStateContext';
import type {CreateReleaseIntegrationModalOptions} from 'sentry/components/modals/createReleaseIntegrationModal';
import type {SaveQueryModalProps} from 'sentry/components/modals/explore/saveQueryModal';
import type {InsightChartModalOptions} from 'sentry/components/modals/insightChartModal';
import type {InviteRow} from 'sentry/components/modals/inviteMembersModal/types';
import type {PrivateGamingSdkAccessModalProps} from 'sentry/components/modals/privateGamingSdkAccessModal';
import type {ReprocessEventModalOptions} from 'sentry/components/modals/reprocessEventModal';
import type {ConsoleModalProps} from 'sentry/components/onboarding/consoleModal';
import type {
  CustomRepo,
  CustomRepoFormData,
  CustomRepoType,
} from 'sentry/types/debugFiles';
import type {Event} from 'sentry/types/event';
import type {IssueOwnership} from 'sentry/types/group';
import type {MissingMember, Organization, OrgRole} from 'sentry/types/organization';
import type {Project} from 'sentry/types/project';
import {trackAnalytics} from 'sentry/utils/analytics';
import type {AddToDashboardModalProps} from 'sentry/views/dashboards/modals/addToDashboardModal';
import type {DashboardWidgetQuerySelectorModalOptions} from 'sentry/views/dashboards/modals/dashboardWidgetQuerySelectorModal';
import type {DataWidgetViewerModalOptions} from 'sentry/views/dashboards/modals/dataWidgetViewerModal';
import type {ImportDashboardFromFileModalProps} from 'sentry/views/dashboards/modals/importDashboardFromFileModal';
import {DisplayType} from 'sentry/views/dashboards/types';
import type {AttributeBreakdownViewerModalOptions} from 'sentry/views/explore/components/attributeBreakdowns/attributeBreakdownViewerModal';

type ModalRenderPropKeys = keyof ModalRenderProps;

type EmailVerificationModalOptions = {actionMessage?: string; onClose?: () => void};

type InviteMembersModalOptions = {
  initialData?: Array<Partial<InviteRow>>;
  onClose?: () => void;
  source?: string;
};

export async function openEmailVerification({
  onClose,
  ...args
}: EmailVerificationModalOptions = {}) {
  const {EmailVerificationModal: Modal} =
    await import('sentry/components/modals/emailVerificationModal');

  openModal(deps => <Modal {...deps} {...args} />, {onClose});
}

interface OpenDiffModalOptions extends Omit<
  React.ComponentProps<typeof import('sentry/components/modals/diffModal').DiffModal>,
  ModalRenderPropKeys
> {
  project: Project;
}

export async function openDiffModal(options: OpenDiffModalOptions) {
  const {DiffModal: Modal, modalCss} = await import('sentry/components/modals/diffModal');

  openModal(deps => <Modal {...deps} {...options} />, {modalCss});
}

type CreateTeamModalOptions = Omit<
  React.ComponentProps<
    typeof import('sentry/components/modals/createTeamModal').CreateTeamModal
  >,
  ModalRenderPropKeys
>;

export async function openCreateTeamModal(options: CreateTeamModalOptions) {
  const {CreateTeamModal: Modal} =
    await import('sentry/components/modals/createTeamModal');

  openModal(deps => <Modal {...deps} {...options} />);
}

type CreateOwnershipRuleModalOptions = {
  issueId: string;
  /**
   * The organization to create a rules for
   */
  organization: Organization;
  /**
   * The project to create a rules for
   */
  project: Project;
  /**
   * Theme object
   */
  theme: Theme;
  /**
   * Suggestions will be created from the current event
   */
  eventData?: Event;
};

/**
 * Open the edit ownership modal within issue details
 */
export async function openIssueOwnershipRuleModal(
  options: CreateOwnershipRuleModalOptions
) {
  const {IssueOwnershipRuleModal: Modal, modalCss} =
    await import('sentry/components/modals/issueOwnershipRuleModal');

  openModal(deps => <Modal {...deps} {...options} />, {
    modalCss: modalCss(options.theme),
  });
}

export type EditOwnershipRulesModalOptions = {
  onSave: (ownership: IssueOwnership) => void;
  organization: Organization;
  ownership: IssueOwnership;
  project: Project;
  theme: Theme;
};

export async function openEditOwnershipRules(options: EditOwnershipRulesModalOptions) {
  const {EditOwnershipRulesModal: Modal, modalCss} =
    await import('sentry/components/modals/editOwnershipRulesModal');

  openModal(deps => <Modal {...deps} {...options} />, {
    closeEvents: 'escape-key',
    modalCss: modalCss(options.theme),
  });
}

export async function toggleCommandPalette(
  options: ModalOptions = {},
  organization: Organization,
  state: CommandPaletteState,
  dispatch: CommandPaletteDispatch,
  source: 'button' | 'keyboard',
  openSeerExplorer?: (options?: {initialQuery?: string}) => void
) {
  const {CommandPalette: Modal, modalCss} =
    await import('sentry/components/commandPalette/ui/commandPalette');

  function closeCommandPaletteModal() {
    dispatch({type: 'toggle modal'});
  }

  if (state.open) {
    closeCommandPaletteModal();
    closeModal();
  } else {
    trackAnalytics('command_palette.opened', {organization, source});
    dispatch({type: 'toggle modal'});
    openModal(
      deps => <Modal {...deps} {...options} openSeerExplorer={openSeerExplorer} />,
      {modalCss, onClose: closeCommandPaletteModal}
    );
  }
}
type RecoveryModalOptions = {authenticatorName: string};

export async function openRecoveryOptions(options: RecoveryModalOptions) {
  const {RecoveryOptionsModal: Modal} =
    await import('sentry/components/modals/recoveryOptionsModal');

  openModal(deps => <Modal {...deps} {...options} />);
}

export type TeamAccessRequestModalOptions = {
  memberId: string;
  orgId: string;
  teamId: string;
};

export async function openTeamAccessRequestModal(options: TeamAccessRequestModalOptions) {
  const {CreateTeamAccessRequestModal: Modal} =
    await import('sentry/components/modals/teamAccessRequestModal');

  openModal(deps => <Modal {...deps} {...options} />);
}

type DebugFileSourceModalOptions = {
  onSave: (data: CustomRepoFormData) => Promise<void>;
  organization: Organization;
  sourceType: CustomRepoType;
  onClose?: () => void;
  sourceConfig?: CustomRepo;
};

export async function openDebugFileSourceModal({
  onClose,
  ...restOptions
}: DebugFileSourceModalOptions) {
  const {DebugFileCustomRepository: Modal, modalCss} =
    await import('sentry/components/modals/debugFileCustomRepository');

  openModal(deps => <Modal {...deps} {...restOptions} />, {modalCss, onClose});
}

export async function openInviteMembersModal({
  onClose,
  ...args
}: InviteMembersModalOptions = {}) {
  const {InviteMembersModal: Modal, modalCss} =
    await import('sentry/components/modals/inviteMembersModal');

  openModal(deps => <Modal {...deps} {...args} />, {modalCss, onClose});
}

type InviteMissingMembersModalOptions = {
  allowedRoles: OrgRole[];
  missingMembers: MissingMember[];
  onClose: () => void;
  organization: Organization;
};

export async function openInviteMissingMembersModal({
  onClose,
  ...args
}: InviteMissingMembersModalOptions) {
  const {InviteMissingMembersModal, modalCss} =
    await import('sentry/components/modals/inviteMissingMembersModal');

  openModal(deps => <InviteMissingMembersModal {...deps} {...args} />, {
    modalCss,
    onClose,
  });
}

export async function openAddToDashboardModal(options: AddToDashboardModalProps) {
  const {AddToDashboardModal: Modal, modalCss} =
    await import('sentry/views/dashboards/modals/addToDashboardModal');

  openModal(deps => <Modal {...deps} {...options} />, {
    closeEvents: 'escape-key',
    modalCss,
  });
}

export async function openImportDashboardFromFileModal(
  options: ImportDashboardFromFileModalProps
) {
  const {ImportDashboardFromFileModal: Modal, modalCss} =
    await import('sentry/views/dashboards/modals/importDashboardFromFileModal');

  openModal(deps => <Modal {...deps} {...options} />, {
    closeEvents: 'escape-key',
    modalCss,
  });
}

export async function openReprocessEventModal(options: ReprocessEventModalOptions) {
  const {ReprocessingEventModal} =
    await import('sentry/components/modals/reprocessEventModal');

  openModal(deps => <ReprocessingEventModal {...deps} {...options} />);
}

export async function demoSignupModal() {
  const {DemoSignUpModal: Modal, modalCss} =
    await import('sentry/components/modals/demoSignUp');

  openModal(deps => <Modal {...deps} />, {modalCss});
}

type DemoEndModalOptions = {tour: string};

export async function demoEndModal(options: DemoEndModalOptions) {
  const {default: Modal, modalCss} =
    await import('sentry/components/modals/demoEndModal');

  openModal(deps => <Modal {...deps} {...options} />, {modalCss});
}

export async function openDashboardWidgetQuerySelectorModal(
  options: DashboardWidgetQuerySelectorModalOptions
) {
  const {DashboardWidgetQuerySelectorModal: Modal, modalCss} =
    await import('sentry/views/dashboards/modals/dashboardWidgetQuerySelectorModal');

  openModal(deps => <Modal {...deps} {...options} />, {
    closeEvents: 'escape-key',
    modalCss,
  });
}

export async function openWidgetViewerModal({
  onClose,
  ...options
}: DataWidgetViewerModalOptions & {onClose?: () => void}) {
  if (options.widget.displayType === DisplayType.TEXT) {
    const {TextWidgetViewerModal: Modal, modalCss} =
      await import('sentry/views/dashboards/modals/textWidgetViewerModal');
    openModal(deps => <Modal {...deps} {...options} />, {
      closeEvents: 'none',
      modalCss,
      backdrop: {zIndex: 'widgetBuilderDrawer'},
      onClose,
    });
  } else {
    const {DataWidgetViewerModal: Modal, modalCss} =
      await import('sentry/views/dashboards/modals/dataWidgetViewerModal');
    openModal(deps => <Modal {...deps} {...options} />, {
      closeEvents: 'none',
      modalCss,
      backdrop: {zIndex: 'widgetBuilderDrawer'},
      onClose,
    });
  }
}

export async function openCreateNewIntegrationModal() {
  const {CreateNewIntegrationModal: Modal} =
    await import('sentry/components/modals/createNewIntegrationModal');

  openModal(deps => <Modal {...deps} />);
}

export async function openCreateReleaseIntegration(
  options: CreateReleaseIntegrationModalOptions
) {
  const {CreateReleaseIntegrationModal: Modal} =
    await import('sentry/components/modals/createReleaseIntegrationModal');

  openModal(deps => <Modal {...deps} {...options} />);
}

type NavigateToExternalLinkModalOptions = {linkText: string};

export async function openNavigateToExternalLinkModal(
  options: NavigateToExternalLinkModalOptions
) {
  const {NavigateToExternalLinkModal: Modal} =
    await import('sentry/components/modals/navigateToExternalLinkModal');

  openModal(deps => <Modal {...deps} {...options} />);
}

export async function openConsoleModal(options: ConsoleModalProps) {
  const {ConsoleModal: Modal, modalCss} =
    await import('sentry/components/onboarding/consoleModal');
  openModal(deps => <Modal {...deps} {...options} />, {modalCss});
}

export async function openInsightChartModal(options: InsightChartModalOptions) {
  const {
    default: Modal,
    modalCss,
    fullscreenModalCss,
  } = await import('sentry/components/modals/insightChartModal');

  openModal(deps => <Modal {...deps} {...options} />, {
    modalCss: options.fullscreen ? fullscreenModalCss : modalCss,
  });
}

export async function openAddTempestCredentialsModal(options: {
  organization: Organization;
  origin: 'onboarding' | 'project-creation' | 'project-settings';
  project: Project;
}) {
  const {default: Modal} =
    await import('sentry/components/modals/addTempestCredentialsModal');

  openModal(deps => <Modal {...deps} {...options} />);
}

export async function openSaveQueryModal(options: SaveQueryModalProps) {
  const {SaveQueryModal: Modal} =
    await import('sentry/components/modals/explore/saveQueryModal');

  openModal(deps => <Modal {...deps} {...options} />);
}

export async function openPrivateGamingSdkAccessModal(
  options: PrivateGamingSdkAccessModalProps
) {
  const {PrivateGamingSdkAccessModal} =
    await import('sentry/components/modals/privateGamingSdkAccessModal');

  openModal(deps => <PrivateGamingSdkAccessModal {...deps} {...options} />);
}

type InsightInfoModalOptions = {children: React.ReactNode; title: string};

export async function openInsightInfoModal(options: InsightInfoModalOptions) {
  const {InsightInfoModal} =
    await import('sentry/views/preprod/buildDetails/main/insights/insightInfoModal');

  openModal(deps => <InsightInfoModal {...deps} {...options} />);
}

export async function openAttributeBreakdownViewerModal(
  options: AttributeBreakdownViewerModalOptions
) {
  const {default: Modal, modalCss} =
    await import('sentry/views/explore/components/attributeBreakdowns/attributeBreakdownViewerModal');

  openModal(deps => <Modal {...deps} {...options} />, {modalCss});
}
