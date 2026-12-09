import {useCallback, useEffect, useMemo, useRef, useState} from 'react';
import styled from '@emotion/styled';
import {useDebouncer} from '@tanstack/react-pacer';

import {Input} from '@sentry/scraps/input';
import type {FormSize} from '@sentry/scraps/theme';

import type {MentionComposer} from 'sentry/components/activity/note/mentionComposer/mentionComposer';
import {t} from 'sentry/locale';
import type {NoteType} from 'sentry/types/alerts';
import {localStorageWrapper} from 'sentry/utils/localStorage';

interface ActivityNoteInputProps {
  itemKey: string;
  onSubmit: (data: NoteType) => Promise<void>;
  storageKey: string;
  minHeight?: number;
  placeholder?: string;
  variant?: 'compact' | 'full';
}

type DraftStorage = Record<string, string>;

interface LoadedComposer {
  Component: typeof MentionComposer;
  shouldFocus: boolean;
}

// Shared so every input on the page swaps in the editor once one of them loads it.
let composerPromise: Promise<typeof MentionComposer> | undefined;
let loadedComposer: typeof MentionComposer | undefined;

function loadComposer() {
  composerPromise ??=
    import('sentry/components/activity/note/mentionComposer/mentionComposer').then(
      module => {
        loadedComposer = module.MentionComposer;
        return module.MentionComposer;
      },
      error => {
        // Let the next interaction retry the chunk.
        composerPromise = undefined;
        throw error;
      }
    );
  return composerPromise;
}

function fetchFromStorage(storageKey: string): DraftStorage | null {
  const storage = localStorageWrapper.getItem(storageKey);
  if (!storage) {
    return null;
  }

  try {
    return JSON.parse(storage) as DraftStorage;
  } catch {
    return null;
  }
}

function saveToStorage(storageKey: string, drafts: DraftStorage) {
  try {
    localStorageWrapper.setItem(storageKey, JSON.stringify(drafts));
  } catch {
    // Draft persistence is best-effort.
  }
}

export function ActivityNoteInput({
  itemKey,
  storageKey,
  variant,
  onSubmit,
  minHeight,
  placeholder,
}: ActivityNoteInputProps) {
  const value = useMemo(() => {
    const drafts = fetchFromStorage(storageKey);
    return drafts?.[itemKey] ?? '';
  }, [itemKey, storageKey]);

  const draftSave = useDebouncer(
    (newValue: string) => {
      const currentDrafts = fetchFromStorage(storageKey) ?? {};
      saveToStorage(storageKey, {...currentDrafts, [itemKey]: newValue});
    },
    {wait: 150}
  );

  async function handleSubmit(data: NoteType) {
    draftSave.cancel();
    await onSubmit(data);

    const drafts = fetchFromStorage(storageKey) ?? {};
    if (Object.hasOwn(drafts, itemKey)) {
      // oxlint-disable-next-line react/todo
      const {[itemKey]: _submittedDraft, ...remainingDrafts} = drafts;
      saveToStorage(storageKey, remainingDrafts);
    }
  }

  // The editor brings the form and mention libraries with it and most page
  // views never comment, so a look-alike stands in until the user reaches for it.
  const [composer, setComposer] = useState<LoadedComposer | null>(() =>
    loadedComposer ? {Component: loadedComposer, shouldFocus: false} : null
  );
  const frameRef = useRef<HTMLDivElement>(null);
  const shellRef = useRef<HTMLDivElement>(null);

  const load = useCallback(() => {
    loadComposer().then(
      Component =>
        setComposer(
          current =>
            current ?? {
              Component,
              shouldFocus:
                shellRef.current !== null && document.activeElement === shellRef.current,
            }
        ),
      () => {}
    );
  }, []);

  const shouldFocus = composer?.shouldFocus ?? false;
  useEffect(() => {
    if (shouldFocus) {
      frameRef.current?.querySelector<HTMLElement>('[contenteditable]')?.focus();
    }
  }, [shouldFocus]);

  if (composer) {
    return (
      <ActivityInputFrame ref={frameRef}>
        <composer.Component
          initialValue={value}
          minHeight={minHeight}
          mode="create"
          placeholder={placeholder}
          onSubmit={handleSubmit}
          onValueChange={draftSave.maybeExecute}
          variant={variant}
        />
      </ActivityInputFrame>
    );
  }

  const isCompact = variant === 'compact';
  return (
    <ActivityInputFrame>
      <ComposerShell
        ref={shellRef}
        role="combobox"
        aria-expanded={false}
        aria-haspopup="listbox"
        aria-label={t('Add a comment')}
        aria-multiline
        tabIndex={0}
        size={isCompact ? 'sm' : undefined}
        style={isCompact ? undefined : {minHeight: minHeight ?? 140}}
        data-placeholder={
          placeholder ?? t('Add a comment.\nTag users with @, or teams with #')
        }
        onFocus={load}
        onPointerEnter={load}
      >
        {value}
      </ComposerShell>
    </ActivityInputFrame>
  );
}

export function ActivityInputFrame({
  children,
  ref,
}: React.PropsWithChildren<{ref?: React.Ref<HTMLDivElement>}>) {
  return (
    <Frame ref={ref} data-test-id="activity-input-frame">
      {children}
    </Frame>
  );
}

// Emotion retains Input's ref type after changing the rendered element.
const InputDiv = Input.withComponent('div') as React.ComponentType<
  React.ComponentPropsWithRef<'div'> & {size?: FormSize}
>;

// Mirrors the editor's resting styles so the swap does not move anything.
const ComposerShell = styled(InputDiv)`
  height: auto;
  overflow: auto;
  cursor: text;
  line-height: ${p => p.theme.font.lineHeight.comfortable};
  white-space: pre-wrap;
  overflow-wrap: anywhere;

  &:empty::before {
    color: ${p => p.theme.tokens.content.secondary};
    content: attr(data-placeholder);
    pointer-events: none;
    white-space: pre-wrap;
  }
`;

const Frame = styled('div')`
  color: ${p => p.theme.tokens.content.primary};
  container-type: inline-size;
  min-width: 0;
`;
