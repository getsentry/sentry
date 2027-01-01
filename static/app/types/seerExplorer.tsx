/** The UI entry point that started a chat, recorded on the new run. */
export type SeerExplorerChatReferrer =
  | 'command_palette.tab'
  | 'command_palette.no_results'
  // A message Autofix posts into the chat, e.g. a next step handed to the agent.
  | 'autofix'
  // An "Ask Seer" question; the chat starts with the user's reply to it.
  | 'ask_seer.autofix_step'
  | 'ask_seer.conversations_chart'
  | 'ask_seer.dashboard_widget'
  | 'ask_seer.investigation'
  // "Ask Seer" in the dropped data drawer, which sends its question right away.
  | 'ask_seer.dropped_data';

/**
 * A query to auto-submit once Explorer opens. It has to name its entry point, so
 * a new caller can't start untagged chats.
 */
export type SeerExplorerForwardedQuery =
  | {initialQuery: string; initialQueryReferrer: SeerExplorerChatReferrer}
  | {initialQuery?: undefined; initialQueryReferrer?: SeerExplorerChatReferrer};
