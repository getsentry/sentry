import type {Block, ToolLink} from './types';

/**
 * Tool formatter function type.
 * Takes parsed args, loading state, and optional tool link metadata.
 * Implement one for each tool that needs custom display.
 */
type ToolFormatter = (
  args: Record<string, any>,
  isLoading: boolean,
  toolLinkParams?: Record<string, any> | null
) => string;

/**
 * Registry of custom tool formatters.
 * Add new tools here to customize their display.
 */
export const TOOL_FORMATTERS: Record<string, ToolFormatter> = {
  telemetry_index_list_nodes: (args, isLoading) => {
    const keyword = args.keyword || 'items';
    return isLoading ? `Scanning for ${keyword}...` : `Scanned for ${keyword}`;
  },

  telemetry_index_dependencies: (args, isLoading) => {
    const title = args.title || 'item';
    return isLoading ? `Tracing the flow of ${title}...` : `Traced the flow of ${title}`;
  },

  google_search: (args, isLoading) => {
    const question = args.question || 'query';
    return isLoading ? `Googling '${question}'...` : `Googled '${question}'`;
  },

  telemetry_live_search: (args, isLoading, resultMetadata) => {
    const question = args.question || 'data';
    const dataset = args.dataset || 'spans';
    const projectSlugs: string[] = args.project_slugs
      ? ([] as string[]).concat(args.project_slugs)
      : [];

    const projectInfo = projectSlugs.length > 0 ? ` in ${projectSlugs.join(', ')}` : '';

    if (dataset === 'issues') {
      return isLoading
        ? `Searching for issues${projectInfo}: '${question}'...`
        : `Searched for issues${projectInfo}: '${question}'`;
    }

    if (dataset === 'errors') {
      return isLoading
        ? `Searching for errors${projectInfo}: '${question}'...`
        : `Searched for errors${projectInfo}: '${question}'`;
    }

    if (dataset === 'logs') {
      return isLoading
        ? `Querying logs${projectInfo}: '${question}'...`
        : `Queried logs${projectInfo}: '${question}'`;
    }

    if (dataset === 'metrics' || dataset === 'tracemetrics') {
      return isLoading
        ? `Querying metrics${projectInfo}: '${question}'...`
        : `Queried metrics${projectInfo}: '${question}'`;
    }

    // Default to spans dataset
    return isLoading
      ? `Querying spans${projectInfo}: '${question}'...`
      : resultMetadata?.mode === 'traces'
        ? `Queried traces${projectInfo}: '${question}'...`
        : `Queried spans${projectInfo}: '${question}'`;
  },

  get_trace_waterfall: (args, isLoading) => {
    const traceId = args.trace_id || '';
    const spanId = args.span_id;
    if (spanId) {
      return isLoading
        ? `Digging into span ${spanId.slice(0, 8)}...`
        : `Dug into span ${spanId.slice(0, 8)}`;
    }
    return isLoading
      ? `Viewing waterfall for trace ${traceId.slice(0, 8)}...`
      : `Viewed waterfall for trace ${traceId.slice(0, 8)}`;
  },

  get_issue_details: (args, isLoading, resultMetadata) => {
    const {issue_id, start, end, event_id} = args;

    if (event_id) {
      // For backwards compatibility. event_id arg only present in an older version (issue_and_event_details)
      return isLoading
        ? `Analyzing event ${event_id.slice(0, 8)}...`
        : `Analyzed event ${event_id.slice(0, 8)}`;
    }

    if (issue_id) {
      if (start && end) {
        return isLoading
          ? `Inspecting issue ${issue_id} between ${start} to ${end}...`
          : `Inspected issue ${resultMetadata?.short_id || issue_id} between ${start} to ${end}`;
      }
      return isLoading
        ? `Inspecting issue ${issue_id}...`
        : `Inspected issue ${resultMetadata?.short_id || issue_id}`;
    }

    // shouldn't happen (issue_id required)
    return isLoading ? 'Inspecting issue...' : 'Inspected issue';
  },

  get_event_details: (args, isLoading, resultMetadata) => {
    const {event_id, issue_id, start, end} = args;

    // event ID mode
    if (event_id) {
      return isLoading
        ? `Analyzing event ${event_id.slice(0, 8)}...`
        : `Analyzed event ${event_id.slice(0, 8)}`;
    }

    // recommended event mode
    if (issue_id) {
      if (start && end) {
        return isLoading
          ? `Analyzing recommended event for issue ${issue_id}, sampled from ${start} to ${end}...`
          : `Analyzed recommended event for ${resultMetadata?.short_id || `issue ${issue_id}`}, sampled from ${start} to ${end}`;
      }
      return isLoading
        ? `Analyzing recommended event for issue ${issue_id}...`
        : `Analyzed recommended event for ${resultMetadata?.short_id || `issue ${issue_id}`}`;
    }

    // shouldn't happen (either event_id or issue_id required)
    return isLoading ? 'Analyzing event...' : 'Analyzed event';
  },

  code_search: (args, isLoading) => {
    const repoName = args.repo_name || 'repository';
    const mode = args.mode || 'search';
    const path = args.path;
    const pattern = args.pattern;

    switch (mode) {
      case 'read_file':
        if (path) {
          return isLoading
            ? `Reading ${path} from ${repoName}...`
            : `Read ${path} from ${repoName}`;
        }
        return isLoading
          ? `Reading file from ${repoName}...`
          : `Read file from ${repoName}`;

      case 'find_files':
        if (pattern) {
          return isLoading
            ? `Finding files matching '${pattern}' in ${repoName}...`
            : `Found files matching '${pattern}' in ${repoName}`;
        }
        return isLoading
          ? `Finding files in ${repoName}...`
          : `Found files in ${repoName}`;

      case 'search_content':
        if (pattern) {
          return isLoading
            ? `Searching for '${pattern}' in ${repoName}...`
            : `Searched for '${pattern}' in ${repoName}`;
        }
        return isLoading
          ? `Searching code in ${repoName}...`
          : `Searched code in ${repoName}`;

      default:
        return isLoading
          ? `Searching code in ${repoName}...`
          : `Searched code in ${repoName}`;
    }
  },

  git_search: (args, isLoading) => {
    const repoName = args.repo_name || 'repository';
    const sha = args.sha;
    const filePath = args.file_path;
    const startDate = args.start_date;
    const endDate = args.end_date;

    if (sha) {
      const shortSha = sha.slice(0, 7);
      return isLoading
        ? `Digging up commit ${shortSha} from ${repoName}...`
        : `Dug up commit ${shortSha} from ${repoName}`;
    }

    // Build date range string if dates are provided
    let dateRangeStr = '';
    if (startDate || endDate) {
      if (startDate && endDate) {
        dateRangeStr = ` from ${startDate} to ${endDate}`;
      } else if (startDate) {
        dateRangeStr = ` since ${startDate}`;
      } else if (endDate) {
        dateRangeStr = ` until ${endDate}`;
      }
    }

    if (filePath) {
      return isLoading
        ? `Excavating commits affecting '${filePath}'${dateRangeStr} in ${repoName}...`
        : `Excavated commits affecting '${filePath}'${dateRangeStr} in ${repoName}`;
    }

    return isLoading
      ? `Excavating commit history${dateRangeStr} in ${repoName}...`
      : `Excavated commit history${dateRangeStr} in ${repoName}`;
  },

  get_replay_details: (args, isLoading) => {
    const replayId = args.replay_id || '';
    const shortReplayId = replayId.slice(0, 8);
    return isLoading
      ? `Watching replay ${shortReplayId}...`
      : `Watched replay ${shortReplayId}`;
  },

  get_profile_flamegraph: (args, isLoading) => {
    const profileId = args.profile_id || '';
    const shortProfileId = profileId.slice(0, 8);
    return isLoading
      ? `Sampling profile ${shortProfileId}...`
      : `Sampled profile ${shortProfileId}`;
  },

  get_metric_attributes: (args, isLoading) => {
    const metricName = args.metric_name || '';
    const traceId = args.trace_id || '';
    const shortTraceId = traceId.slice(0, 8);
    return isLoading
      ? `Double-clicking on metric '${metricName}' in trace ${shortTraceId}...`
      : `Double-clicked on metric '${metricName}' in trace ${shortTraceId}`;
  },

  get_log_attributes: (args, isLoading) => {
    const message = args.log_message_substring || '';
    const traceId = args.trace_id || '';
    const shortTraceId = traceId.slice(0, 8);
    return isLoading
      ? `Examining logs matching '*${message.slice(0, 20)}*' in trace ${shortTraceId}...`
      : `Examined logs matching '*${message.slice(0, 20)}*' in trace ${shortTraceId}`;
  },

  code_file_edit: (args, isLoading, toolLinkParams) => {
    const repoName = args.repo_name || 'repository';
    const path = args.path || 'file';

    if (toolLinkParams?.empty_results) {
      return `Edit to ${path} in ${repoName} was rejected`;
    }
    if (toolLinkParams?.pending_approval) {
      return `Edit to ${path} in ${repoName} is pending your approval`;
    }
    return isLoading
      ? `Editing ${path} in ${repoName}...`
      : `Edited ${path} in ${repoName}`;
  },

  code_file_write: (args, isLoading, toolLinkParams) => {
    const repoName = args.repo_name || 'repository';
    const path = args.path || 'file';
    const content = args.content;

    // Determine action based on content
    const isDelete = content === '';
    const action = isDelete ? 'Delete' : 'Write';
    const actionPast = isDelete ? 'Deleted' : 'Wrote';
    const actionPresent = isDelete ? 'Deleting' : 'Writing';
    const actionPending = isDelete ? 'Delete' : 'Write';

    if (toolLinkParams?.empty_results) {
      return `${action} to ${path} in ${repoName} was rejected`;
    }
    if (toolLinkParams?.pending_approval) {
      return `${actionPending} to ${path} in ${repoName} is pending your approval`;
    }

    return isLoading
      ? `${actionPresent} ${path} in ${repoName}...`
      : `${actionPast} ${path} in ${repoName}`;
  },

  search_sentry_docs: (args, isLoading) => {
    const question = args.question || 'query';
    return isLoading
      ? `Scouring Sentry docs: '${question}'...`
      : `Scoured Sentry docs: '${question}'`;
  },

  todo_write: (args, isLoading, toolLinkParams) => {
    if (isLoading) {
      const count = args.todos?.length || 0;
      return count === 1 ? 'Updating todo list...' : `Updating ${count} todos...`;
    }
    // Use the summary from metadata if available
    return toolLinkParams?.summary || 'Updated todo list';
  },

  ask_user_question: (args, isLoading, toolLinkParams) => {
    const count = Array.isArray(args.questions) ? args.questions.length : 1;
    const questionWord = count === 1 ? 'question' : 'questions';

    // Show pending state when awaiting user response
    if (toolLinkParams?.pending_question) {
      return `Asking ${count} ${questionWord}...`;
    }

    return isLoading
      ? `Asking ${count} ${questionWord}...`
      : `Asked ${count} ${questionWord}`;
  },

  read_file: (args, isLoading) => {
    const repo = args.repo_name || 'repository';
    const path = args.path || 'file';
    return isLoading ? `Reading ${path} from ${repo}...` : `Read ${path} from ${repo}`;
  },

  edit_file: (args, isLoading) => {
    const repo = args.repo_name || 'repository';
    const path = args.path || 'file';
    return isLoading ? `Editing ${path} in ${repo}...` : `Edited ${path} in ${repo}`;
  },

  write_file: (args, isLoading) => {
    const repo = args.repo_name || 'repository';
    const path = args.path || 'file';
    return isLoading ? `Writing ${path} in ${repo}...` : `Wrote ${path} in ${repo}`;
  },

  bash: (args, isLoading) => {
    if (!args.description || typeof args.description !== 'string') {
      return isLoading ? 'Using bash tool' : 'Used bash tool';
    }
    const description = args.description || '';
    return (description[0] || '').toUpperCase() + args.description.slice(1);
  },
};

/**
 * Parse JSON args safely, returning empty object on failure
 */
function parseToolArgs(argsString: string): Record<string, any> {
  try {
    return JSON.parse(argsString);
  } catch {
    return {};
  }
}

/**
 * Get display strings for all tool calls in a block.
 * Uses custom formatters from TOOL_FORMATTERS registry, falls back to generic message.
 * Tool links are aligned with tool calls by index and contain metadata like rejection status.
 */
export function getToolsStringFromBlock(block: Block): string[] {
  const tools: string[] = [];
  const isLoading = block.loading ?? false;
  const toolCalls = block.message.tool_calls || [];
  const toolLinks = block.tool_links || [];
  const toolResults = block.tool_results || [];

  const toolLinkByCallId = new Map<string, ToolLink | null>();
  toolResults.forEach((result, idx) => {
    if (result?.tool_call_id) {
      toolLinkByCallId.set(result.tool_call_id, toolLinks[idx] ?? null);
    }
  });

  for (const tool of toolCalls) {
    const toolLink = (tool.id ? toolLinkByCallId.get(tool.id) : undefined) ?? null;
    const formatter = TOOL_FORMATTERS[tool.function];

    if (formatter) {
      // Use custom formatter with tool link params for metadata like rejection status
      const args = parseToolArgs(tool.args);
      tools.push(formatter(args, isLoading, toolLink?.params));
    } else if (tool.function.startsWith('artifact_write_')) {
      // Handle artifact_write_<artifact_name> tools
      const artifactName = tool.function
        .replace('artifact_write_', '')
        .replace(/_/g, ' ');
      tools.push(
        isLoading
          ? `Submitting ${artifactName} artifact...`
          : `Submitted ${artifactName} artifact`
      );
    } else {
      // Fall back to generic message
      const verb = isLoading ? 'Using' : 'Used';
      tools.push(`${verb} ${tool.function} tool`);
    }
  }

  return tools;
}
