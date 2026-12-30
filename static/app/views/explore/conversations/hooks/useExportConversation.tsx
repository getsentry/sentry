import {useCallback, useState} from 'react';
import * as Sentry from '@sentry/react';
import {
  CancelledError,
  InfiniteQueryObserver,
  useQueryClient,
  type InfiniteData,
} from '@tanstack/react-query';

import {toast} from '@sentry/scraps/toast';

import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {t} from 'sentry/locale';
import {trackAnalytics} from 'sentry/utils/analytics';
import type {ApiResponse} from 'sentry/utils/api/apiFetch';
import type {InfiniteApiQueryKey} from 'sentry/utils/api/apiQueryKey';
import type {ParsedHeader} from 'sentry/utils/parseLinkHeader';
import {copyToClipboard} from 'sentry/utils/useCopyToClipboard';
import {useOrganization} from 'sentry/utils/useOrganization';
import {conversationToAtif} from 'sentry/views/explore/conversations/utils/conversationAtif';
import {
  extractMessagesFromNodes,
  messagesToMarkdown,
} from 'sentry/views/explore/conversations/utils/conversationMessages';
import {
  buildExportFilename,
  downloadTextFile,
} from 'sentry/views/explore/conversations/utils/exportConversation';

import {
  buildConversationNodes,
  type ConversationApiResponse,
  getConversationQueryOptions,
  type UseConversationsOptions,
} from './useConversation';

const MAX_EXPORT_SPANS = 50_000;

type ConversationInfiniteData = InfiniteData<
  ApiResponse<ConversationApiResponse>,
  ParsedHeader | undefined
>;

interface ConversationExport extends ReturnType<typeof buildConversationNodes> {
  title: string | null;
}

export interface UseExportConversationResult {
  copyConversation: () => void;
  downloadAtif: () => void;
  downloadConversation: () => void;
  isExporting: boolean;
}

export function useExportConversation(
  conversation: UseConversationsOptions
): UseExportConversationResult {
  const queryClient = useQueryClient();
  const organization = useOrganization();
  const {selection} = usePageFilters();
  const [isExporting, setIsExporting] = useState(false);

  const runExport = useCallback(
    async (deliver: (result: ConversationExport) => void | Promise<void>) => {
      const options = getConversationQueryOptions(organization, conversation, selection);

      const toExport = (
        data: InfiniteData<ApiResponse<ConversationApiResponse>>
      ): ConversationExport => {
        const spans = data.pages.flatMap(page => page.json.spans ?? []);
        return {
          ...buildConversationNodes(spans, {organization}),
          title: data.pages[0]?.json.title ?? null,
        };
      };

      const cached = queryClient.getQueryData(options.queryKey) as
        | ConversationInfiniteData
        | undefined;
      const lastPage = cached?.pages.at(-1);
      const fullyCached =
        !!lastPage &&
        !options.getNextPageParam(
          lastPage,
          cached!.pages,
          cached!.pageParams.at(-1),
          cached!.pageParams
        );

      // Fast path: everything is cached, so deliver within the user gesture
      // (no await first) to keep clipboard/download activation.
      if (fullyCached) {
        await deliver(toExport(cached!));
        return;
      }

      const conversationQueryKey: InfiniteApiQueryKey = options.queryKey;
      const exportQueryKey = [...conversationQueryKey, {export: true}] as const;

      await queryClient.cancelQueries({queryKey: exportQueryKey});
      queryClient.removeQueries({queryKey: exportQueryKey});

      const observer = new InfiniteQueryObserver(queryClient, {
        ...options,
        queryKey: exportQueryKey,
        initialData: cached,
      });

      setIsExporting(true);
      try {
        let result = observer.getCurrentResult();
        while (!result.data || result.hasNextPage) {
          result = await observer.fetchNextPage({throwOnError: true});
          const loaded =
            result.data?.pages.reduce(
              (total, page) => total + (page.json.spans?.length ?? 0),
              0
            ) ?? 0;
          if (loaded >= MAX_EXPORT_SPANS) {
            break;
          }
        }

        observer.destroy();
        setIsExporting(false);
        if (result.data) {
          await deliver(toExport(result.data));
        }
      } catch (error) {
        observer.destroy();
        setIsExporting(false);
        if (error instanceof CancelledError) {
          return;
        }
        Sentry.captureException(error);
        toast.error(t('Failed to export transcript'));
      }
    },
    [queryClient, organization, conversation, selection]
  );

  const copyConversation = useCallback(
    () =>
      void runExport(async ({nodes}) => {
        trackAnalytics('conversations.detail.copy-conversation', {organization});
        await copyToClipboard(messagesToMarkdown(extractMessagesFromNodes(nodes)), {
          successMessage: t('Copied transcript to clipboard'),
          errorMessage: t('Failed to copy transcript. Try downloading instead.'),
        });
      }),
    [runExport, organization]
  );

  const downloadConversation = useCallback(
    () =>
      void runExport(({nodes, title}) => {
        trackAnalytics('conversations.detail.export-conversation', {
          organization,
          format: 'markdown',
        });
        downloadTextFile(
          buildExportFilename(title, conversation.conversationId, 'md'),
          messagesToMarkdown(extractMessagesFromNodes(nodes)),
          'text/markdown'
        );
        toast.success(t('Transcript exported'));
      }),
    [runExport, organization, conversation.conversationId]
  );

  const downloadAtif = useCallback(
    () =>
      void runExport(({nodes, nodeTraceMap, title}) => {
        trackAnalytics('conversations.detail.export-conversation', {
          organization,
          format: 'atif',
        });
        downloadTextFile(
          buildExportFilename(title, conversation.conversationId, 'atif.jsonl'),
          conversationToAtif({
            conversationId: conversation.conversationId,
            nodes,
            nodeTraceMap,
            title,
          }),
          'application/x-ndjson'
        );
        toast.success(t('Transcript exported'));
      }),
    [runExport, organization, conversation.conversationId]
  );

  return {copyConversation, downloadAtif, downloadConversation, isExporting};
}
