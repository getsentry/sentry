import {Fragment, useId, useState} from 'react';
import {useDebouncedValue} from '@tanstack/react-pacer';
import {skipToken, useQuery} from '@tanstack/react-query';

import {ProjectAvatar} from '@sentry/scraps/avatar';
import {Button} from '@sentry/scraps/button';
import {Input} from '@sentry/scraps/input';
import {Flex, Stack} from '@sentry/scraps/layout';
import type {ModalRenderProps} from '@sentry/scraps/modal';
import {Heading, Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';
import type {BaseGroup, ShortIdResponse} from 'sentry/types/group';
import {IssueCategory} from 'sentry/types/group';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {useOrganization} from 'sentry/utils/useOrganization';

interface MergeIssueModalProps extends Pick<
  ModalRenderProps,
  'Header' | 'Body' | 'Footer' | 'closeModal'
> {
  issue: BaseGroup;
  onMerge: (otherId: string) => void;
}

type LookupResult = {error?: string; loading?: boolean; match?: BaseGroup};

function parseIssueId(value: string) {
  if (/^(?:\d+|[\w-]+-[a-zA-Z0-9]+)$/.test(value)) {
    return value;
  }

  if (/^https?:\/\//i.test(value) && URL.canParse(value)) {
    return new URL(value).pathname.match(/\/issues\/(\d+)(?:\/|$)/)?.[1];
  }

  return null;
}

function IssuePreview({issue}: {issue: BaseGroup}) {
  return (
    <Stack gap="xs" padding="md" borderColor="secondary" radius="md">
      <Flex align="center" gap="sm">
        <ProjectAvatar project={issue.project} size={16} />
        <Text size="sm" variant="muted" ellipsis>
          {issue.shortId}
        </Text>
      </Flex>
      <Text bold ellipsis>
        {issue.title}
      </Text>
      {issue.culprit && (
        <Text size="sm" variant="muted" ellipsis>
          {issue.culprit}
        </Text>
      )}
    </Stack>
  );
}

function useMergeIssueLookup(issue: BaseGroup, value: string): LookupResult {
  const organization = useOrganization();
  const [debouncedValue] = useDebouncedValue(value, {wait: 250});
  const issueId = value === debouncedValue ? parseIssueId(value) : undefined;
  const {data, isFetching, isError} = useQuery({
    ...apiOptions.as<ShortIdResponse>()(
      '/organizations/$organizationIdOrSlug/shortids/$issueId/',
      {
        path: issueId ? {organizationIdOrSlug: organization.slug, issueId} : skipToken,
        staleTime: 0,
      }
    ),
    retry: false,
  });

  if (!value || value !== debouncedValue) {
    return {};
  }
  if (!issueId) {
    return {error: t('Enter a valid issue ID or URL.')};
  }
  if (isFetching) {
    return {loading: true};
  }
  if (isError || !data?.group) {
    return {
      error: t('Could not find this issue. Check the ID and your access to the issue.'),
    };
  }
  const match = data.group;
  if (match.id === issue.id) {
    return {error: t('Choose a different issue.')};
  }
  if (match.project.id !== issue.project.id) {
    return {error: t('Only issues in the same project can be merged.')};
  }
  if (match.issueCategory !== IssueCategory.ERROR) {
    return {error: t('Only error issues can be merged.')};
  }
  return {match};
}

export function MergeIssueModal(props: MergeIssueModalProps) {
  const [input, setInput] = useState('');
  const result = useMergeIssueLookup(props.issue, input.trim());

  return (
    <MergeIssueDialog {...props} input={input} onChange={setInput} result={result} />
  );
}

export function MergeIssueDialog({
  issue,
  onMerge,
  Header,
  Body,
  Footer,
  closeModal,
  input,
  onChange,
  result: {match, error, loading},
}: MergeIssueModalProps & {
  input: string;
  onChange: (value: string) => void;
  result: LookupResult;
}) {
  const inputId = useId();
  return (
    <Fragment>
      <Header>
        <Heading as="h3">{t('Merge issues')}</Heading>
      </Header>
      <Body>
        <Stack gap="lg">
          <IssuePreview issue={issue} />
          <Stack gap="sm">
            <Text as="label" htmlFor={inputId} bold>
              {t('Merge with')}
            </Text>
            <Input
              id={inputId}
              autoFocus
              placeholder={t('Issue ID or URL')}
              value={input}
              onChange={event => onChange(event.target.value)}
              aria-invalid={!!error}
              aria-describedby={inputId + '-result'}
            />
            <Stack id={inputId + '-result'} aria-live="polite">
              {error ? (
                <Text variant="danger">{error}</Text>
              ) : match ? (
                <IssuePreview issue={match} />
              ) : loading ? (
                <Text variant="muted">{t('Looking up issue…')}</Text>
              ) : null}
            </Stack>
          </Stack>
          <Text size="sm" variant="muted">
            {t(
              'Sentry keeps the issue it saw first and moves the other issue’s events into it.'
            )}
          </Text>
        </Stack>
      </Body>
      <Footer>
        <Flex gap="sm" justify="end">
          <Button onClick={closeModal}>{t('Cancel')}</Button>
          <Button
            variant="primary"
            disabled={!match}
            onClick={() => {
              if (match) {
                onMerge(match.id);
                closeModal();
              }
            }}
          >
            {t('Merge')}
          </Button>
        </Flex>
      </Footer>
    </Fragment>
  );
}
