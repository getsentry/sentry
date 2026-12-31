import {Fragment} from 'react';
import styled from '@emotion/styled';
import {IconWarning} from '@sentry/icons/warning';

import {Tooltip} from '@sentry/scraps/tooltip';

import {List} from 'sentry/components/list';
import {ListItem} from 'sentry/components/list/listItem';
import {t} from 'sentry/locale';
import type {MetaError} from 'sentry/types/group';
import {capitalize} from 'sentry/utils/string/capitalize';

function formatErrorKind(kind: string) {
  return capitalize(kind.replace(/_/g, ' '));
}

function ErrorMessage({error}: {error?: MetaError}) {
  if (Array.isArray(error)) {
    if (!error[0] && !error[1]?.reason) {
      return null;
    }

    return (
      <div>
        {error[0] && <strong>{formatErrorKind(error[0])}</strong>}
        {error[1]?.reason && <div>{capitalize(error[1].reason)}</div>}
      </div>
    );
  }

  if (!error) {
    return null;
  }

  return <Fragment>{formatErrorKind(error)}</Fragment>;
}

export function AnnotatedTextErrors({errors = []}: {errors: MetaError[] | undefined}) {
  if (!errors.length) {
    return null;
  }

  return (
    <StyledTooltip
      aria-label={t('Processing errors')}
      title={
        errors.length === 1 ? (
          <ErrorMessage error={errors[0]} />
        ) : (
          <Errors symbol="bullet">
            {errors.map((error, index) => (
              <ErrorItem key={index}>
                <ErrorMessage error={error} />
              </ErrorItem>
            ))}
          </Errors>
        )
      }
    >
      <StyledIconWarning variant="danger" data-test-id="annotated-text-error-icon" />
    </StyledTooltip>
  );
}

const StyledTooltip = styled(Tooltip)`
  margin-left: ${p => p.theme.space.sm};
`;

const StyledIconWarning = styled(IconWarning)`
  vertical-align: middle;
`;

const Errors = styled(List)``;

const ErrorItem = styled(ListItem)`
  text-align: left;
`;
