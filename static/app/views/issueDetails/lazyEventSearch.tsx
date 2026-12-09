import {useCallback, useRef, useState} from 'react';
import {IconSearch} from '@sentry/icons/search';

import {InputGroup} from '@sentry/scraps/input';

import {t} from 'sentry/locale';

import type {EventSearch, EventSearchProps} from './eventSearch';

const importEventSearch = () => import('./eventSearch');

interface LoadedEventSearch {
  Component: typeof EventSearch;
  autoFocus: boolean;
}

/**
 * The search query builder is the largest single dependency of the issue
 * details header and most page views never touch it. Shows a look-alike input
 * (an existing query as plain text) until the user reaches for it, then swaps in
 * the real search bar with the same query and focus.
 */
export function LazyEventSearch(props: EventSearchProps) {
  const {query, queryBuilderProps} = props;
  const [loaded, setLoaded] = useState<LoadedEventSearch | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const loadingRef = useRef(false);

  const load = useCallback(() => {
    if (loadingRef.current) {
      return;
    }
    loadingRef.current = true;
    importEventSearch().then(
      module => {
        setLoaded({
          Component: module.EventSearch,
          autoFocus:
            inputRef.current !== null && document.activeElement === inputRef.current,
        });
      },
      () => {
        // Leave the shell in place so the next interaction retries the chunk.
        loadingRef.current = false;
      }
    );
  }, []);

  if (loaded) {
    const {Component, autoFocus} = loaded;
    return (
      <Component
        {...props}
        queryBuilderProps={
          autoFocus ? {...queryBuilderProps, autoFocus} : queryBuilderProps
        }
      />
    );
  }

  const label = queryBuilderProps?.label ?? t('Filter events\u2026');
  const placeholder = queryBuilderProps?.placeholder ?? t('Filter events\u2026');

  return (
    <InputGroup className={props.className}>
      <InputGroup.LeadingItems disablePointerEvents>
        <IconSearch size="sm" variant="muted" />
      </InputGroup.LeadingItems>
      <InputGroup.Input
        ref={inputRef}
        readOnly
        aria-label={label}
        placeholder={placeholder}
        value={query}
        onFocus={load}
        onPointerEnter={load}
      />
    </InputGroup>
  );
}
