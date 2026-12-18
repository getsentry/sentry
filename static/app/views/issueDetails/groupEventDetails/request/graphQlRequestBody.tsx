import {useEffect, useRef} from 'react';
import styled from '@emotion/styled';
import * as Sentry from '@sentry/react';
import Prism from 'prismjs';

import {Alert} from '@sentry/scraps/alert';
import {loadPrismLanguage} from '@sentry/scraps/codeBlock';
import {Grid, Stack} from '@sentry/scraps/layout';

import {List} from 'sentry/components/list';
import {KeyValueTableDataRow} from 'sentry/components/tables/keyValueTable/keyValueTableDataRow';
import {t, tn} from 'sentry/locale';
import type {EntryRequestDataGraphQl, Event} from 'sentry/types/event';
import {uniq} from 'sentry/utils/array/uniq';
import {defined} from 'sentry/utils/defined';
import {omit} from 'sentry/utils/object/omit';

type GraphQlBodyProps = {data: EntryRequestDataGraphQl['data']; event: Event};

type GraphQlError = {
  locations?: Array<{column: number; line: number}>;
  message?: string;
  path?: string[];
};

function compareLowercase(a: string, b: string) {
  const aLower = a.toLowerCase();
  const bLower = b.toLowerCase();
  return aLower < bLower ? -1 : aLower > bLower ? 1 : 0;
}

function getGraphQlErrorsFromResponseContext(event: Event): GraphQlError[] {
  const responseData = event.contexts?.response?.data;

  if (
    responseData &&
    typeof responseData === 'object' &&
    'errors' in responseData &&
    Array.isArray(responseData.errors)
  ) {
    return responseData.errors.filter(
      (error): error is GraphQlError => typeof error === 'object' && error !== null
    );
  }

  return [];
}

function getErrorLineNumbers(errors: GraphQlError[]): number[] {
  return uniq(
    errors.flatMap(
      error =>
        error.locations?.map(loc => loc?.line).filter(line => typeof line === 'number') ??
        []
    )
  );
}

function formatErrorAlertMessage(error: GraphQlError) {
  const {locations, message} = error;

  if (!locations || locations.length === 0) {
    return message;
  }

  const prefix = locations
    .filter(loc => defined(loc.line) && defined(loc.column))
    .map(loc => t('Line %s Column %s', loc.line, loc.column))
    .join(', ');

  return `${prefix}: ${message}`;
}

function ErrorsAlert({errors}: {errors: GraphQlError[]}) {
  const errorsWithMessage = errors.filter(
    error => error.message && error.message.length > 0
  );

  if (errorsWithMessage.length === 0) {
    return null;
  }

  return (
    <Alert.Container>
      <StyledAlert
        variant="danger"
        expand={
          <List symbol="bullet">
            {errorsWithMessage.map((error, i) => (
              <li key={i}>{formatErrorAlertMessage(error)}</li>
            ))}
          </List>
        }
      >
        {tn(
          'There was %s GraphQL error raised during this request.',
          'There were %s errors raised during this request.',
          errorsWithMessage.length
        )}
      </StyledAlert>
    </Alert.Container>
  );
}

export function GraphQlRequestBody({data, event}: GraphQlBodyProps) {
  const ref = useRef<HTMLElement | null>(null);

  // https://prismjs.com/plugins/line-highlight/
  useEffect(() => {
    // oxlint-disable-next-line react/todo
    import('prismjs/plugins/line-highlight/prism-line-highlight');
  }, []);

  useEffect(() => {
    const element = ref.current;
    if (!element) {
      return;
    }

    if ('graphql' in Prism.languages) {
      Prism.highlightElement(element);
      return;
    }

    loadPrismLanguage('graphql', {
      logger: Sentry.logger,
      onLoad: () => Prism.highlightElement(element),
    });
  }, []);

  const errors = getGraphQlErrorsFromResponseContext(event);
  const erroredLines = getErrorLineNumbers(errors);

  return (
    <Stack gap="sm">
      <pre className="language-graphql" data-line={erroredLines.join(',')}>
        <code className="language-graphql" ref={ref}>
          {data.query}
        </code>
      </pre>
      <ErrorsAlert errors={errors} />
      <Grid columns="fit-content(50%) 1fr" gap="0 lg">
        {Object.entries(omit(data, ['query']))
          .toSorted(([a], [b]) => compareLowercase(a, b))
          .map(([key, value]) => (
            <KeyValueTableDataRow
              key={key}
              item={{key, subject: key, value: value as React.ReactNode}}
            />
          ))}
      </Grid>
    </Stack>
  );
}

const StyledAlert = styled(Alert)`
  margin-top: -${p => p.theme.space.md};
`;
