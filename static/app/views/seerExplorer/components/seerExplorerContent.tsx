import {
  Fragment,
  memo,
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  type ReactNode,
} from 'react';
import {useTheme} from '@emotion/react';
import styled from '@emotion/styled';
import {mergeRefs} from '@react-aria/utils';
import {IconClose} from '@sentry/icons/close';
import {skipToken, useQuery} from '@tanstack/react-query';

import {Button} from '@sentry/scraps/button';
import type {ComposerValue} from '@sentry/scraps/composer';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {usePictureInPicture} from '@sentry/scraps/pictureInPicture';
import {toast} from '@sentry/scraps/toast';

import {SINGLE_RUN_FEATURE_ID} from 'sentry/components/events/autofix/useExplorerAutofix';
import {
  AutofixChatProvider,
  useAutofixOutOfCreditsEmbeds,
  type SendMessageOptions,
} from 'sentry/components/seer/autofixChatContext';
import {SEER_AGENTS_PROJECT_ID} from 'sentry/constants';
import {t} from 'sentry/locale';
import type {OrganizationIntegration} from 'sentry/types/integrations';
import type {SeerExplorerChatReferrer} from 'sentry/types/seerExplorer';
import {trackAnalytics} from 'sentry/utils/analytics';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {
  canManageIntegrations,
  integrationRequiresUpgrade,
} from 'sentry/utils/integrationUtil';
import type {SeerCreditDenialReason} from 'sentry/utils/seer/useSeerCreditCheck';
import {useDeferredSessionStorage} from 'sentry/utils/useDeferredSessionStorage';
import {useDimensions} from 'sentry/utils/useDimensions';
import {useFeedbackForm} from 'sentry/utils/useFeedbackForm';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useProjects} from 'sentry/utils/useProjects';
import {useTimeout} from 'sentry/utils/useTimeout';
import {useUser} from 'sentry/utils/useUser';
import {getConversationsUrlForExternalUse} from 'sentry/views/explore/conversations/utils/urlParams';
import {PRIMARY_HEADER_HEIGHT} from 'sentry/views/navigation/constants';
import {getBlockChatPrompt} from 'sentry/views/seerExplorer/chatPrompt';
import {useChatCreditCheck} from 'sentry/views/seerExplorer/hooks/useChatCreditCheck';
import {useChatSuggestions} from 'sentry/views/seerExplorer/hooks/useChatSuggestions';
import {useCopySessionDataToClipboard} from 'sentry/views/seerExplorer/hooks/useCopySessionDataToClipboard';
import {usePendingUserInput} from 'sentry/views/seerExplorer/hooks/usePendingUserInput';
import {useSeerExplorer} from 'sentry/views/seerExplorer/hooks/useSeerExplorer';
import {useSeerHarnessV2Chat} from 'sentry/views/seerExplorer/hooks/useSeerHarnessV2Chat';
import {useStartInvestigation} from 'sentry/views/seerExplorer/hooks/useStartInvestigation';
import {
  useSeerExplorerChatDispatch,
  useSeerExplorerChatState,
} from 'sentry/views/seerExplorer/seerExplorerChatStateContext';
import type {
  Block,
  ChatSuggestion,
  PendingUserInput,
  SeerExplorerRunId,
  SeerExplorerSidebarPosition,
} from 'sentry/views/seerExplorer/types';
import {
  getExplorerFeedbackOptions,
  getExplorerUrl,
  isHarnessConversationId,
  useSeerExplorerDeepLink,
  useSeerExplorerResumeDeepLink,
} from 'sentry/views/seerExplorer/utils';

import {ChatPromptMessage} from './chat/chatPrompt';
import {groupTranscript, ResponseGroup} from './chat/responseGroup';
import {findLatestTodos} from './chat/toolUse';
import {BlockComponent} from './chat';
import {ChatModelPicker} from './chatModelPicker';
import {ComposerAlertSlot, getComposerAlert} from './composerAlertSlot';
import {EmptyState, getSuggestionsExitDelay} from './emptyState';
import {useExplorerMenu} from './explorerMenu';
import {InputSection} from './inputSection';
import {getPendingUserInputPrompt, isReauthEnabled} from './pendingUserInputDock';
import {SeerExplorerHeader} from './seerExplorerHeader';
import {SeerExplorerSettingsMenu} from './seerExplorerSettingsMenu';
import {SeerSelectionToggle} from './seerSelectionToggle';

export const INPUT_STORAGE_KEY_PREFIX = 'seer-explorer-draft';

type ComposerDraft = ComposerValue & {
  /** Where a forwarded query put back in the composer came from, until it's sent or cleared. */
  referrer?: SeerExplorerChatReferrer;
};

const EMPTY_INPUT: ComposerDraft = {text: '', mentions: []};

// Pressing only these, or Enter, doesn't show that the user is working in the composer.
const MODIFIER_KEYS = new Set(['Alt', 'Control', 'Meta', 'Shift']);

/**
 * Wraps the shared header content with the surface's chrome. The drawer passes
 * a `<DrawerHeader>` wrapper; when omitted, the sidebar shell is used (a plain
 * `<header>` with its own close button). `onClose` docks back from a popped-out
 * window or closes the surface.
 */
type RenderHeader = (args: {
  children: ReactNode;
  isPoppedOut: boolean;
  onClose: () => void;
}) => ReactNode;

function SidebarHeaderShell({
  children,
  onClose,
}: {
  children: ReactNode;
  onClose: () => void;
}) {
  const theme = useTheme();
  return (
    <Flex
      as="header"
      align="center"
      gap="md"
      height={`${PRIMARY_HEADER_HEIGHT}px`}
      padding="0 lg"
      background="primary"
      borderBottomColor="primary"
      flexShrink={0}
      // Run the divider to the screen edge while the controls stay inset.
      style={{
        marginLeft: 'calc(-1 * var(--safe-area-left, 0px))',
        marginRight: 'calc(-1 * var(--safe-area-right, 0px))',
        paddingLeft: `calc(${theme.space.lg} + var(--safe-area-left, 0px))`,
        paddingRight: `calc(${theme.space.lg} + var(--safe-area-right, 0px))`,
      }}
    >
      <Button
        icon={<IconClose />}
        onClick={onClose}
        variant="transparent"
        size="xs"
        aria-label={t('Close Seer')}
        tooltipProps={{title: t('Close')}}
      />
      {children}
    </Flex>
  );
}

export function SeerExplorerContent({
  getPageReferrer,
  initialQuery,
  initialQueryReferrer,
  appendInitialQuery,
  autoFocusComposer = true,
  onClose,
  onPopOut,
  onUse,
  renderHeader,
  sidebarPosition,
  onSidebarPositionChange,
}: {
  getPageReferrer: () => string;
  /** Closes the current surface (drawer / sidebar). */
  onClose: () => void;
  /** Submit `initialQuery` into the open run rather than only an empty one. */
  appendInitialQuery?: boolean;
  /** Focus the composer on mount. Off when Seer opened without a user action. */
  autoFocusComposer?: boolean;
  initialQuery?: string;
  /** Where `initialQuery` came from, recorded on the run it starts. */
  initialQueryReferrer?: SeerExplorerChatReferrer;
  /**
   * Hides the current surface once its content moves to the popped-out window.
   * Defaults to `onClose`.
   */
  onPopOut?: () => void;
  onSidebarPositionChange?: (position: SeerExplorerSidebarPosition) => void;
  /**
   * Called when the user types in the composer, sends a message (before Seer
   * responds), starts a new chat, or opens a session from the chat history or
   * a link.
   */
  onUse?: () => void;
  /** Surface chrome for the header. Defaults to the sidebar shell. */
  renderHeader?: RenderHeader;
  sidebarPosition?: SeerExplorerSidebarPosition;
}) {
  const organization = useOrganization({allowNull: true});
  const {projects} = useProjects();
  const user = useUser();
  const {
    pipWindow,
    isSupported: isPipSupported,
    requestPipWindow,
    closePipWindow,
  } = usePictureInPicture();
  const isPoppedOut = pipWindow !== null;

  // Close the active surface: dock back from the popped-out window, otherwise
  // close the drawer/sidebar.
  const handleClose = () => {
    if (isPoppedOut) {
      closePipWindow();
    } else {
      onClose();
    }
  };

  const rootRef = useRef<HTMLDivElement>(null);

  const handleTogglePictureInPicture = () => {
    if (isPoppedOut) {
      // Re-dock back into the originating surface.
      closePipWindow();
      return;
    }
    // Match the popped-out window to the current (resizable) panel width.
    const panelWidth = rootRef.current?.getBoundingClientRect().width;
    requestPipWindow({
      width: panelWidth ? Math.round(panelWidth) : 480,
      height: Math.round(window.innerHeight * 0.9),
      // Open at the browser's default placement rather than wherever the window
      // happened to be left last time.
      preferInitialWindowPlacement: true,
    })
      .then(() => (onPopOut ?? onClose)())
      .catch(() => {
        // Failed to open the PiP window — keep the current surface open.
      });
  };

  const composerRef = useRef<HTMLDivElement>(null);
  const scrollContainerRef = useRef<HTMLDivElement>(null);
  const userScrolledUpRef = useRef(false);
  /** A new chat was started and the composer should take focus once it is back. */
  const pendingComposerFocusRef = useRef(false);

  const focusInput = useCallback(() => {
    composerRef.current?.focus();
  }, []);

  // - Session data and mutators ----------------------------------------------
  const explorerChat = useSeerExplorer();
  const harnessV2Chat = useSeerHarnessV2Chat();
  // New chats start on harness v2; earlier Explorer chats stay on Explorer.
  const isHarnessV2Enabled = !!organization?.features.includes(
    'use-harness-v2-for-ask-seer'
  );
  const isHarnessV2Chat =
    isHarnessV2Enabled &&
    (explorerChat.runId === null || isHarnessConversationId(explorerChat.runId));
  const {
    runId,
    sessionData,
    hasLoadedSession,
    featureId,
    billingFeature,
    ownerOnly,
    isBusy,
    isError,
    hasSessionLoadError,
    errorStatusCode,
    isTimedOut,
    sendMessage: sendToOpenChat,
    requestError,
    startNewSession,
    switchToRun,
    respondToUserInput,
    interruptRun,
    hasSentInterrupt,
    chatModelSelection,
  } = isHarnessV2Chat ? harnessV2Chat : explorerChat;
  const sendHarnessV2Message = harnessV2Chat.sendMessage;
  // An explicit `null` run id starts a new chat. If `use-harness-v2-for-ask-seer` is
  // enabled, that chat goes to harness v2 even from an Explorer chat.
  const sendMessage = useCallback(
    (...args: Parameters<typeof sendToOpenChat>) => {
      onUse?.();
      return args[2] === null && isHarnessV2Enabled
        ? sendHarnessV2Message(...args)
        : sendToOpenChat(...args);
    },
    [isHarnessV2Enabled, onUse, sendHarnessV2Message, sendToOpenChat]
  );

  // Persist the input draft per-run so drawer closes / run switches
  // don't lose the user's in-progress text.
  const {
    value: storedInputValue,
    setValue: setInputValue,
    reset: clearInput,
  } = useDeferredSessionStorage<ComposerDraft | string>(
    runId === null ? null : `${INPUT_STORAGE_KEY_PREFIX}:${runId}`,
    EMPTY_INPUT
  );

  const inputValue = useMemo<ComposerValue>(
    () => ({
      text:
        typeof storedInputValue === 'string' ? storedInputValue : storedInputValue.text,
      mentions: [],
    }),
    [storedInputValue]
  );
  const draftReferrer =
    typeof storedInputValue === 'string' ? undefined : storedInputValue.referrer;

  // Put a message that failed to send back in the composer, unless the user has
  // already started typing something else.
  useEffect(() => {
    const failedQuery = requestError?.query;
    if (failedQuery) {
      setInputValue(current =>
        // Backwards compatibility for drafts saved as a string in sessionStorage.
        (typeof current === 'string' ? current : current.text).trim()
          ? current
          : {text: failedQuery, mentions: [], referrer: requestError.referrer}
      );
    }
  }, [requestError, setInputValue]);

  const {chatPrompt, draftQuery, linkPromptChatId, newChatId, pendingRestart} =
    useSeerExplorerChatState();
  // Whether the user has engaged with the link prompt now in the composer. Reset for each
  // prompt a link fills in, since a new chat can take more than one.
  const isLinkPromptTouchedRef = useRef(false);
  const chatDispatch = useSeerExplorerChatDispatch();

  // Show forwarded text in the new chat's composer for the user to review and send. It goes
  // above anything they already typed, so it stays in view while they review it.
  useEffect(() => {
    if (draftQuery === null || runId !== null) {
      return;
    }
    setInputValue(current => {
      // Backwards compatibility for drafts saved as a string in sessionStorage.
      const typed = (typeof current === 'string' ? current : current.text).trim();
      return {text: typed ? `${draftQuery}\n\n${typed}` : draftQuery, mentions: []};
    });
    isLinkPromptTouchedRef.current = false;
    chatDispatch({type: 'set draft query', payload: null});
    focusInput();
  }, [draftQuery, runId, setInputValue, chatDispatch, focusInput]);

  // Put back the question a failed reply answered, on every failure. The error only exists
  // for the run on screen, and this panel only exists while Explorer is showing.
  useEffect(() => {
    if (requestError?.chatPrompt) {
      chatDispatch({type: 'restore chat prompt', payload: requestError.chatPrompt});
    }
  }, [requestError, chatDispatch]);

  const ownedByOther =
    sessionData?.owner_user_id !== undefined &&
    sessionData.owner_user_id !== null &&
    sessionData.owner_user_id.toString() !== user.id;
  const isLegacyBillingRun =
    !isHarnessV2Chat && runId !== null && hasLoadedSession && !billingFeature;
  // An existing run stays locked until its billing attribution loads. While that
  // state is unloaded, non-null session data is the optimistic session from a run
  // this client just created, so a failed first GET must not lock its composer.
  const isBillingStatePending =
    !isHarnessV2Chat && runId !== null && !hasLoadedSession && sessionData === null;
  const readOnly =
    (ownedByOther && ownerOnly) || isBillingStatePending || isLegacyBillingRun;

  const blocks = useMemo(() => sessionData?.blocks || [], [sessionData?.blocks]);
  const canRetry =
    sessionData?.status === 'processing' || sessionData?.status === 'error';
  const inputRevision = sessionData?.input_revision;
  const retryTarget = useMemo(() => {
    if (!canRetry) {
      return null;
    }
    const insertIndex = blocks.findLastIndex(block => block.message.role === 'user');
    const block = blocks[insertIndex];
    if (!block?.message.content?.trim()) {
      return null;
    }
    return {
      blockId: block.id,
      inputRevision,
      insertIndex,
      query: block.message.content,
      chatPrompt: getBlockChatPrompt(block),
    };
  }, [blocks, canRetry, inputRevision]);
  const isAwaitingUserInput = sessionData?.status === 'awaiting_user_input';
  const pendingInput = sessionData?.pending_user_input ?? null;
  const isAgentWriteApprovalPending =
    isAwaitingUserInput && pendingInput?.input_type === 'agent_write_approval';
  const isEmptyState = blocks.length === 0 && !(isAwaitingUserInput && pendingInput);
  // Only when the error empty state is what's on screen. A live conversation that hits a
  // transient poll error still has its transcript and must keep its composer.
  const showLoadError = isEmptyState && (isError || hasSessionLoadError);
  const showEmptyState = isEmptyState && (!chatPrompt || showLoadError);

  // - Pending user input (file approval + questions) -------------------------
  // The prompt itself comes from `getPendingUserInputPrompt`; the composer carries the question
  // and diff controls.
  const pendingUserInputState = usePendingUserInput({
    isAwaitingUserInput,
    pendingInput,
    respondToUserInput,
    scrollContainerRef,
    userScrolledUpRef,
  });
  const {
    isFileApprovalPending,
    fileApprovalIndex,
    fileApprovalTotalPatches,
    handleFileApprovalApprove,
    handleFileApprovalReject,
    isQuestionPending,
    questionIndex,
    totalQuestions,
    currentQuestion,
    canSubmitQuestion,
    handleQuestionNext,
    handleQuestionBack,
    handleQuestionMoveUp,
    handleQuestionMoveDown,
    isReauthPending,
    reauthData,
    handleReauthComplete,
  } = pendingUserInputState;

  const showFileApprovalBar =
    isFileApprovalPending && fileApprovalIndex < fileApprovalTotalPatches;
  const showQuestionBar = isQuestionPending && !!currentQuestion;

  // - Credits ----------------------------------------------------------------
  // Checked only while the composer is up. A read-only or failed chat takes no
  // message, and the approval and question bars replace the composer while Seer
  // waits on an answer to a message it already has.
  const isComposerShown =
    !readOnly && !showLoadError && !showFileApprovalBar && !showQuestionBar;
  const {
    hasEnoughCredits,
    hasCheckedSinceMount,
    showOutOfCreditsNotice,
    chatDenialReason,
  } = useChatCreditCheck({
    billingFeature,
    enabled: isComposerShown,
    featureId,
    isRestartPending: !!pendingRestart,
    requestError,
    sessionData,
  });
  // A question forwarded from elsewhere waits for that check (see the
  // auto-submit below) and goes first. Until it does, the user's own sends wait
  // too, or one would land ahead of it and the forwarded question would be
  // dropped, or sent after it.
  const isForwardedQueryWaiting =
    !hasCheckedSinceMount &&
    !!initialQuery?.trim() &&
    (isEmptyState || !!appendInitialQuery);
  // Gates every way this panel starts a message: the composer, suggestions, retry,
  // `/investigate`, and the autofix embeds.
  const isSendBlocked = !hasEnoughCredits || isForwardedQueryWaiting;
  // An autofix card that can't afford its next step keeps its buttons, disabled,
  // and leaves the notice to the composer, where it stays in view. The chat's
  // own notice wins, so the card's waits for the chat's check to answer. While
  // the approval or question bar stands in for the composer, there's nowhere to
  // put it, so cards show their own.
  const {isAutofixOutOfCredits, autofixDenialReason, reportOutOfCredits} =
    useAutofixOutOfCreditsEmbeds();

  const suggestions = useChatSuggestions({
    enabled: isEmptyState && !chatPrompt && !showLoadError && !isBusy && !readOnly,
    allowStructuredContext: true,
  });
  const handleSuggestionClick = useCallback(
    (suggestion: ChatSuggestion, position: number) => {
      if (!suggestions.isLoading) {
        trackAnalytics('seer.explorer.suggestion_clicked', {
          organization,
          referrer: getPageReferrer(),
          source: suggestions.source,
          position,
          kind: suggestion.kind,
          action_type: suggestion.action_type ?? undefined,
        });
      }
      sendMessage(suggestion.text);
    },
    [suggestions, organization, getPageReferrer, sendMessage]
  );

  // A question can't be answered in a run that won't take a reply (someone else's, or one
  // that failed to load), so it moves to a new chat instead of being lost.
  useEffect(() => {
    if (chatPrompt && (ownedByOther || isLegacyBillingRun || showLoadError)) {
      chatDispatch({type: 'set run id', payload: null});
      chatDispatch({type: 'set chat prompt', payload: chatPrompt});
    }
  }, [chatPrompt, ownedByOther, isLegacyBillingRun, showLoadError, chatDispatch]);

  // Whether the org has an active Slack integration installed. Slack is an
  // org-level integration, so this reflects the organization, not the user.
  const {data: slackIntegrations = []} = useQuery({
    ...apiOptions.as<OrganizationIntegration[]>()(
      '/organizations/$organizationIdOrSlug/integrations/',
      {
        path: organization ? {organizationIdOrSlug: organization.slug} : skipToken,
        query: {providerKey: 'slack', includeConfig: 0},
        staleTime: 0,
      }
    ),
    refetchOnWindowFocus: true,
  });
  const activeSlackIntegrations = slackIntegrations.filter(
    integration =>
      integration.status === 'active' &&
      integration.organizationIntegrationStatus === 'active'
  );
  const hasSlackIntegration = activeSlackIntegrations.length > 0;
  // Only surface the reinstall CTA to users who can actually reinstall. Settings
  // already gates the upgrade button on `canManageIntegrations`; without the same
  // check here, members without `org:integrations` get a dead-end nudge.
  const needsSlackUpgrade = activeSlackIntegrations.some(integrationRequiresUpgrade);
  const showSlackUpgradeAlert =
    needsSlackUpgrade && !!organization && canManageIntegrations(organization);

  // Auto-submit the initial query forwarded from the command palette, but only
  // if the session is still empty (don't clobber an active run) unless the
  // caller asked to add to the open run. The ref dedupes within a single mount;
  // each *new* forward remounts this component (the drawer via `openDrawer`, the
  // sidebar via a `key` on the forward nonce), which re-arms the submit.
  const lastAutoSubmittedQueryRef = useRef<string | null>(null);
  useEffect(() => {
    const query = initialQuery?.trim();
    if (!query || lastAutoSubmittedQueryRef.current === query) {
      return;
    }
    if (!isEmptyState && !appendInitialQuery) {
      return;
    }
    // Do not decide where to send an appended query until the existing run's
    // billing attribution has loaded. A failed load is handled below by
    // starting a fresh run.
    if (isBillingStatePending && !showLoadError) {
      return;
    }
    // The panel opens with the check in flight; sending before it answers would skip it.
    if (!hasCheckedSinceMount) {
      return;
    }
    lastAutoSubmittedQueryRef.current = query;
    if (!hasEnoughCredits) {
      // Keep the question for after an auto-reload, unless the user has a draft there already.
      setInputValue(current =>
        (typeof current === 'string' ? current : current.text).trim()
          ? current
          : {text: query, mentions: [], referrer: initialQueryReferrer}
      );
      return;
    }
    if (readOnly || showLoadError) {
      // A read-only or failed run cannot accept the forwarded query. Start a
      // fresh run rather than bypassing the same gate used by the composer.
      sendMessage(query, undefined, null, undefined, initialQueryReferrer);
      return;
    }
    sendMessage(query, undefined, undefined, undefined, initialQueryReferrer);
  }, [
    initialQuery,
    initialQueryReferrer,
    appendInitialQuery,
    isEmptyState,
    isBillingStatePending,
    hasCheckedSinceMount,
    hasEnoughCredits,
    readOnly,
    showLoadError,
    sendMessage,
    setInputValue,
  ]);

  // The panel is already open here, so append by default; a `null` run id is how
  // `sendMessage` starts a fresh one.
  const postMessage = useCallback(
    (query: string, options?: SendMessageOptions) => {
      if (options?.newChat) {
        sendMessage(query, undefined, null);
        return;
      }
      sendMessage(query);
    },
    [sendMessage]
  );

  const showReauth = isReauthPending && isReauthEnabled(organization);

  // - Topbar, menu, and slash command handlers -------------------------------
  const copySessionEnabled = runId !== null && !!organization?.slug;
  const {copySessionToClipboard} = useCopySessionDataToClipboard({
    blocks: sessionData?.blocks,
    status: sessionData?.status,
    organization,
    projects,
    enabled: copySessionEnabled,
  });

  const handleCopyLink = useCallback(async () => {
    if (runId === null) {
      return;
    }
    try {
      const url = getExplorerUrl(runId);
      await navigator.clipboard.writeText(url);
      toast.success('Copied link to current chat');
      trackAnalytics('seer.explorer.session_link_copied', {organization});
    } catch {
      toast.error('Failed to copy link to current chat');
    }
  }, [runId, organization]);

  const conversationsUrl = useMemo(() => {
    if (runId === null) {
      return;
    }
    let minTs = Infinity;
    let maxTs = -Infinity;
    for (const block of blocks) {
      const ts = Date.parse(block.timestamp);
      if (Number.isNaN(ts)) {
        continue;
      }
      if (ts < minTs) {
        minTs = ts;
      }
      if (ts > maxTs) {
        maxTs = ts;
      }
    }
    return getConversationsUrlForExternalUse('sentry', runId, {
      start: minTs === Infinity ? undefined : minTs,
      end: maxTs === -Infinity ? undefined : maxTs,
      projects: [SEER_AGENTS_PROJECT_ID],
      referrer: 'seer.agent.in-chat-link',
    });
  }, [runId, blocks]);

  const handleOpenConversations = useCallback(() => {
    // Command handler. Disabled in slash command menu for non-employees
    if (conversationsUrl) {
      window.open(conversationsUrl, '_blank');
    }
  }, [conversationsUrl]);

  const openFeedbackForm = useFeedbackForm();
  const handleFeedback = useCallback(() => {
    if (openFeedbackForm) {
      const feedbackOptions = getExplorerFeedbackOptions(runId);
      openFeedbackForm(feedbackOptions);
    }
  }, [openFeedbackForm, runId]);

  const startInvestigation = useStartInvestigation();

  // - Pop-up menu component --------------------------------------------------

  // The composer only keeps the caret for its own edits, so a command completed
  // from the menu moves it after the new text once that has rendered.
  const completedTextRef = useRef<string | null>(null);
  const completeInput = useCallback(
    (text: string) => {
      completedTextRef.current = text;
      setInputValue({text, mentions: []});
    },
    [setInputValue]
  );
  useLayoutEffect(() => {
    const composer = composerRef.current;
    if (completedTextRef.current !== inputValue.text || !composer) {
      return;
    }
    completedTextRef.current = null;
    composer.focus();
    const selection = composer.ownerDocument.defaultView?.getSelection();
    selection?.selectAllChildren(composer);
    selection?.collapseToEnd();
  }, [inputValue.text]);

  // Extract repo_pr_states from session
  const repoPRStates = useMemo(
    () => sessionData?.repo_pr_states ?? {},
    [sessionData?.repo_pr_states]
  );

  const startNewChat = useCallback(() => {
    onUse?.();
    startNewSession();
  }, [onUse, startNewSession]);

  // Menu component
  const {menu, toolbarMenu, closeMenu} = useExplorerMenu({
    clearInput,
    completeInput,
    inputValue: inputValue.text,
    focusInput,
    composerRef,
    panelSize: 'max',
    slashCommandHandlers: {
      onNew: startNewChat,
      canInvestigate: startInvestigation !== undefined,
      onFeedback: openFeedbackForm ? handleFeedback : undefined,
      onConversations: conversationsUrl ? handleOpenConversations : undefined,
    },
    inputAnchorRef: composerRef,
  });

  const handleBlocksClick = useCallback(() => {
    closeMenu();
  }, [closeMenu]);

  // - Input section handlers -------------------------------------------------
  const canSendMessage =
    !readOnly &&
    !showLoadError &&
    // Harness v2 queues messages sent mid-run, once the conversation exists.
    (!isBusy || (isHarnessV2Chat && runId !== null)) &&
    !isSendBlocked &&
    !!inputValue.text.trim();
  const restartInFlightRef = useRef(false);
  const handleSend = useCallback(() => {
    // Checked before `/investigate`, which starts a run of its own. The draft stays.
    if (isSendBlocked) {
      return;
    }
    const text = inputValue.text.trim();
    // `/investigate` runs here whether or not a question follows it; the menu
    // only completes it. It doesn't wait for Seer to finish responding.
    const investigateMatch = /^\/investigate(?:\s+(.*))?$/s.exec(text);
    if (startInvestigation && investigateMatch) {
      // Keep the question if the investigation doesn't start.
      void startInvestigation(investigateMatch[1]).then(started => {
        if (started) {
          clearInput();
        }
      });
      return;
    }
    if (!canSendMessage) {
      return;
    }
    if (pendingRestart) {
      if (!restartInFlightRef.current) {
        restartInFlightRef.current = true;
        onUse?.();
        pendingRestart
          .onSubmit(text)
          .then(clearInput, () => {})
          .finally(() => {
            restartInFlightRef.current = false;
          });
      }
      return;
    }
    if (draftReferrer) {
      sendMessage(text, undefined, undefined, undefined, draftReferrer);
    } else {
      sendMessage(text);
    }
    clearInput();
    userScrolledUpRef.current = false;
  }, [
    canSendMessage,
    isSendBlocked,
    inputValue,
    draftReferrer,
    pendingRestart,
    startInvestigation,
    sendMessage,
    clearInput,
    onUse,
  ]);

  // Until the prompt is sent or cleared: the user needs to read all of it first. Hidden
  // while a send is underway, since a follow-up typed then is the user's own.
  const isLinkPrompt =
    runId === null &&
    !isBusy &&
    linkPromptChatId === newChatId &&
    !!inputValue.text.trim();
  const handleInputKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    if (e.defaultPrevented || e.nativeEvent.isComposing) {
      return;
    }
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      // Enter only sends a link prompt once the user has clicked in the composer or
      // pressed another key, so it can't go out before they've engaged with it.
      if (!isLinkPrompt || isLinkPromptTouchedRef.current) {
        handleSend();
      }
    } else if (e.key === 'Escape') {
      e.preventDefault();
      handleClose();
    } else if (e.key !== 'Enter' && !MODIFIER_KEYS.has(e.key)) {
      isLinkPromptTouchedRef.current = true;
    }
  };

  const handleInputChange = (value: ComposerValue) => {
    if (value.text.trim()) {
      onUse?.();
    }
    // An edited query still came from where it was forwarded. Once the composer is
    // emptied, what the user types next is their own.
    setInputValue({...value, referrer: value.text.trim() ? draftReferrer : undefined});
    if (linkPromptChatId !== null && !value.text.trim()) {
      chatDispatch({type: 'clear link prompt'});
    }
    composerRef.current?.focus();
  };

  const handleInputClick = () => {
    isLinkPromptTouchedRef.current = true;
    focusInput();
    closeMenu();
  };

  const handleStartNewChat = useCallback(() => {
    startNewChat();
    if (readOnly || showLoadError) {
      // Exactly when `InputSection` renders its disabled branch - a different
      // textarea that never takes `composerRef` - so focusing now would be a
      // no-op. Ask for it once the real composer is back. Starting a chat clears
      // both conditions, so the request cannot outlive the render after it.
      pendingComposerFocusRef.current = true;
      return;
    }
    focusInput();
  }, [startNewChat, focusInput, readOnly, showLoadError]);

  const handleRetry = useCallback(() => {
    if (!retryTarget || readOnly || isSendBlocked) {
      return;
    }
    // Seer rebuilds the retried message from this request, so resend the question it answered.
    const {query, chatPrompt: retryChatPrompt, ...retry} = retryTarget;
    sendMessage(query, retry, undefined, retryChatPrompt);
    userScrolledUpRef.current = false;
  }, [readOnly, isSendBlocked, retryTarget, sendMessage]);

  // - Scroll effects ---------------------------------------------------------

  // Only the value at mount matters: it describes how this surface was opened.
  const autoFocusOnMountRef = useRef(autoFocusComposer);
  useEffect(() => {
    // Scroll to bottom and focus input when drawer opens
    setTimeout(() => {
      if (scrollContainerRef.current) {
        scrollContainerRef.current.scrollTop = scrollContainerRef.current.scrollHeight;
      }
      if (autoFocusOnMountRef.current) {
        composerRef.current?.focus();
      }
    }, 100);
  }, []);

  // Focus the composer once a new chat has actually replaced the error screen.
  // `handleStartNewChat` only arms this while that screen is up, and starting a
  // chat takes it down, so the request is consumed on the very next render.
  useEffect(() => {
    if (!pendingComposerFocusRef.current || readOnly || showLoadError) {
      return;
    }
    pendingComposerFocusRef.current = false;
    focusInput();
  }, [readOnly, showLoadError, focusInput]);

  // Bring a new "Ask Seer" question into view and focus the composer. Deferred like the
  // open effect above, so the drawer has mounted and a closing menu can't steal focus.
  const {start: revealChatPrompt} = useTimeout({
    timeMs: 100,
    onTimeout: () => {
      if (scrollContainerRef.current) {
        scrollContainerRef.current.scrollTop = scrollContainerRef.current.scrollHeight;
      }
      composerRef.current?.focus();
    },
  });
  useEffect(() => {
    if (!chatPrompt && !pendingRestart) {
      return;
    }
    userScrolledUpRef.current = false;
    revealChatPrompt();
  }, [chatPrompt, pendingRestart, revealChatPrompt]);

  // Auto-scroll to bottom when blocks are added or the transcript resizes, unless scrolled up
  const {ref: measureScrollContainerRef, height: transcriptHeight} = useDimensions();
  const mergedScrollContainerRef = useMemo(
    () => mergeRefs<HTMLDivElement>(scrollContainerRef, measureScrollContainerRef),
    [scrollContainerRef, measureScrollContainerRef]
  );
  useEffect(() => {
    if (!userScrolledUpRef.current && scrollContainerRef.current) {
      scrollContainerRef.current.scrollTop = scrollContainerRef.current.scrollHeight;
    }
    // oxlint-disable-next-line react/exhaustive-effect-dependencies
  }, [blocks, transcriptHeight]);

  // Track scroll position to detect if user scrolled up
  useEffect(() => {
    const handleScroll = () => {
      const container = scrollContainerRef.current;
      if (!container) {
        return;
      }

      const {scrollTop, scrollHeight, clientHeight} = container;
      const isAtBottom = scrollHeight - scrollTop - clientHeight < 50; // 50px threshold

      // If user is at/near bottom, mark that they haven't scrolled up
      if (isAtBottom) {
        userScrolledUpRef.current = false;
      } else {
        userScrolledUpRef.current = true;
      }
    };

    const container = scrollContainerRef.current;
    if (container) {
      container.addEventListener('scroll', handleScroll);
      return () => {
        container.removeEventListener('scroll', handleScroll);
      };
    }
    return;
  }, []);

  // Opening a session from the chat history or a link.
  const openRun = useCallback(
    (openRunId: SeerExplorerRunId) => {
      onUse?.();
      switchToRun(openRunId);
    },
    [onUse, switchToRun]
  );
  useSeerExplorerDeepLink({callback: openRun});

  // Resume the run after we return from an OAuth reconnect.
  useSeerExplorerResumeDeepLink({
    onResume: handleReauthComplete,
    ready: !ownedByOther && isReauthPending && !!reauthData,
  });

  // Track when a session times out
  const prevIsTimedOutRef = useRef(false);
  useEffect(() => {
    if (isTimedOut && !prevIsTimedOutRef.current) {
      trackAnalytics('seer.explorer.timed_out', {organization, run_id: runId});
    }
    prevIsTimedOutRef.current = isTimedOut;
  }, [isTimedOut, organization, runId]);

  // Interrupt button and placeholder state
  const interruptState =
    isBusy && hasSentInterrupt
      ? 'requested'
      : isBusy
        ? 'can-interrupt'
        : hasSentInterrupt
          ? 'completed'
          : 'disabled';

  // Chat alerts and requests for the user's input share one slot above the composer, and only
  // the most pressing one shows.
  const composerAlert = getComposerAlert({
    pendingUserInputPrompt: showEmptyState
      ? null
      : getPendingUserInputPrompt({
          canReauth: isReauthEnabled(organization),
          isAwaitingUserInput,
          ownedByOther,
          pendingInput,
          pendingUserInputState,
          readOnly,
        }),
    isComposerShown,
    isLinkPrompt,
    isOutOfCredits: showOutOfCreditsNotice,
    isAutofixOutOfCredits: isAutofixOutOfCredits && hasCheckedSinceMount,
    isRestartPending: !!pendingRestart,
    // A send refused for credits shows no error of its own. The recheck brings up the
    // credits notice instead.
    hasRequestError: !!requestError && !requestError.isOutOfCredits,
    isTimedOut,
    showSlackUpgrade: showSlackUpgradeAlert,
    showSlackReminder:
      showEmptyState &&
      !isBusy &&
      !showLoadError &&
      hasSlackIntegration &&
      !needsSlackUpgrade,
  });

  const headerContent = (
    <SeerExplorerHeader
      disableNewChatButton={runId === null}
      onNewChatClick={handleStartNewChat}
      onChangeSession={openRun}
      onCopySessionClick={copySessionEnabled ? copySessionToClipboard : undefined}
      onCopyLinkClick={runId === null ? undefined : handleCopyLink}
      isPipSupported={isPipSupported}
      isPoppedOut={isPoppedOut}
      onTogglePictureInPicture={handleTogglePictureInPicture}
      canChangeDockPosition={!!onSidebarPositionChange}
    />
  );

  return (
    <AutofixChatProvider
      isBusy={isBusy}
      reportOutOfCredits={isComposerShown ? reportOutOfCredits : undefined}
      sendMessage={readOnly || isSendBlocked ? undefined : postMessage}
    >
      <Stack
        ref={rootRef}
        data-seer-explorer-root=""
        width="100%"
        height="100%"
        position="relative"
        background="primary"
        overflow="hidden"
        containerType="inline-size"
        // Other surfaces that pass `renderHeader` handle their own insets.
        edgeGutter={renderHeader ? undefined : '0'}
        style={renderHeader ? undefined : {paddingBottom: 'var(--safe-area-bottom, 0px)'}}
      >
        {renderHeader ? (
          renderHeader({children: headerContent, isPoppedOut, onClose: handleClose})
        ) : (
          <SidebarHeaderShell onClose={handleClose}>{headerContent}</SidebarHeaderShell>
        )}
        {menu}
        <BlocksContainer ref={mergedScrollContainerRef} onClick={handleBlocksClick}>
          {showEmptyState ? (
            <EmptyState
              composerRef={composerRef}
              hasDraft={inputValue.text.length > 0}
              isLoading={isBusy}
              isError={showLoadError}
              errorStatusCode={errorStatusCode}
              onStartNewChat={showLoadError ? handleStartNewChat : undefined}
              runId={runId}
              onSuggestionClick={
                readOnly || isSendBlocked ? undefined : handleSuggestionClick
              }
              suggestions={suggestions}
            />
          ) : (
            <Fragment>
              <SeerExplorerTranscript
                // Responses keep state such as their start time, so each chat needs its own.
                key={newChatId}
                blocks={blocks}
                runId={runId}
                getPageReferrer={getPageReferrer}
                interactionPending={
                  isFileApprovalPending ||
                  isAgentWriteApprovalPending ||
                  isQuestionPending ||
                  showReauth ||
                  (isAwaitingUserInput && pendingInput?.input_type === 'connect_scm')
                }
                outOfCredits={sessionData?.failure_reason === 'out_of_credits'}
                creditDenialReason={sessionData?.credit_denial_reason ?? null}
                pendingInput={pendingInput}
                readOnly={readOnly}
              />
              {chatPrompt ? <ChatPromptMessage text={chatPrompt.text} /> : null}
            </Fragment>
          )}
        </BlocksContainer>
        <ComposerAlertSlot
          alert={composerAlert}
          autofixDenialReason={autofixDenialReason}
          denialReason={chatDenialReason}
          hasDraft={inputValue.text.length > 0}
          onCancelRestart={() =>
            chatDispatch({type: 'set pending restart', payload: null})
          }
          pendingUserInput={{
            ownedByOther,
            readOnly,
            pendingUserInputState,
            respondToUserInput,
            runId,
          }}
          retry={
            retryTarget && !readOnly
              ? {disabled: isSendBlocked, onRetry: handleRetry}
              : undefined
          }
          slackConfigurationCount={activeSlackIntegrations.length}
          slackReminderExitDelayMs={getSuggestionsExitDelay(suggestions)}
        />
        <InputSection
          enabled={!readOnly && !showLoadError}
          disabledPlaceholder={
            showLoadError || isLegacyBillingRun
              ? t('Start a new chat to keep talking to Seer')
              : isBillingStatePending
                ? t('Loading conversation…')
                : undefined
          }
          inputValue={inputValue}
          canSendMessage={canSendMessage}
          toolbarItems={
            chatModelSelection?.selection ? (
              <Container paddingRight="xs">
                <ChatModelPicker
                  selection={chatModelSelection.selection}
                  defaultSelection={chatModelSelection.defaultSelection}
                  followsDefault={chatModelSelection.followsDefault}
                  models={chatModelSelection.models}
                  onChange={chatModelSelection.setSelection}
                  readOnly={chatModelSelection.readOnly}
                />
              </Container>
            ) : null
          }
          leadingToolbarItems={
            <Flex align="center">
              {toolbarMenu}
              <SeerExplorerSettingsMenu
                isPipSupported={isPipSupported}
                isPoppedOut={isPoppedOut}
                onTogglePictureInPicture={handleTogglePictureInPicture}
                sidebarPosition={sidebarPosition}
                onSidebarPositionChange={onSidebarPositionChange}
                conversationsUrl={conversationsUrl}
              />
              <SeerSelectionToggle />
            </Flex>
          }
          interruptState={interruptState}
          onInputChange={handleInputChange}
          onInputClick={handleInputClick}
          onInterrupt={interruptRun}
          onKeyDown={handleInputKeyDown}
          onSend={handleSend}
          repoPRStates={repoPRStates}
          runId={runId}
          isSingleRun={featureId === SINGLE_RUN_FEATURE_ID}
          composerRef={composerRef}
          fileApprovalActions={
            showFileApprovalBar
              ? {
                  currentIndex: fileApprovalIndex,
                  totalPatches: fileApprovalTotalPatches,
                  onApprove: handleFileApprovalApprove,
                  onReject: handleFileApprovalReject,
                }
              : undefined
          }
          questionActions={
            showQuestionBar
              ? {
                  currentIndex: questionIndex,
                  totalQuestions,
                  canSubmit: canSubmitQuestion,
                  onNext: handleQuestionNext,
                  onBack: handleQuestionBack,
                  onMoveUp: handleQuestionMoveUp,
                  onMoveDown: handleQuestionMoveDown,
                }
              : undefined
          }
        />
      </Stack>
    </AutofixChatProvider>
  );
}

interface SeerExplorerTranscriptProps {
  blocks: Block[];
  /** Why billing refused credit, when `outOfCredits` is set. */
  creditDenialReason: SeerCreditDenialReason | null;
  getPageReferrer: () => string;
  interactionPending: boolean;
  /** The run stopped because the organization ran out of Seer credits. */
  outOfCredits: boolean;
  pendingInput: PendingUserInput | null;
  readOnly: boolean;
  runId: SeerExplorerRunId | null;
}

/**
 * The conversation itself. Memoized so typing in the composer (whose state lives in the parent)
 * doesn't re-render every message, and `ResponseGroup`/`BlockComponent` are memoized so a poll only
 * re-renders the segments whose blocks actually changed.
 */
const SeerExplorerTranscript = memo(function SeerExplorerTranscript({
  blocks,
  creditDenialReason,
  getPageReferrer,
  interactionPending,
  outOfCredits,
  pendingInput,
  readOnly,
  runId,
}: SeerExplorerTranscriptProps) {
  const segments = useMemo(() => groupTranscript(blocks), [blocks]);
  // Walk the conversation once here rather than once per tool block.
  const latestTodos = useMemo(() => findLatestTodos(blocks), [blocks]);

  return segments.map((segment, segmentIndex) => {
    if (segment.kind === 'user') {
      // For slide-in animation that runs on mount. Avoid running this twice on user
      // blocks when blocks are hydrated.
      return (
        <BlockComponent
          key={`user-${segment.index}`}
          block={segment.block}
          blockIndex={segment.index}
          runId={runId ?? undefined}
        />
      );
    }

    return (
      <ResponseGroup
        key={`response-${segment.indices[0]}`}
        group={segment.blocks}
        blockIndex={segment.indices[0]!}
        latestTodos={latestTodos}
        runId={runId ?? undefined}
        getPageReferrer={getPageReferrer}
        interactionPending={interactionPending}
        // The run stopped at its end, so only the last response explains why.
        outOfCredits={outOfCredits && segmentIndex === segments.length - 1}
        creditDenialReason={creditDenialReason}
        pendingInput={pendingInput}
        readOnly={readOnly}
        showThinking
      />
    );
  });
});

const BlocksContainer = styled(Stack)`
  flex: 1;
  overflow-y: auto;
  overflow-x: hidden;
  overscroll-behavior: contain;
`;
