import {Fragment, useState} from 'react';
import styled from '@emotion/styled';
import {IconWarning} from '@sentry/icons/warning';

import {Button} from '@sentry/scraps/button';
import {InputGroup} from '@sentry/scraps/input';
import {Container} from '@sentry/scraps/layout';
import {Tooltip} from '@sentry/scraps/tooltip';

import {t} from 'sentry/locale';
import {pulse} from 'sentry/styles/animations';
import {trackAnalytics} from 'sentry/utils/analytics';
import {WidgetBuilderVersion} from 'sentry/utils/analytics/dashboardsAnalyticsEvents';
import {useOrganization} from 'sentry/utils/useOrganization';
import {DisplayType} from 'sentry/views/dashboards/types';
import {useWidgetBuilderContext} from 'sentry/views/dashboards/widgetBuilder/contexts/widgetBuilderContext';
import {useDashboardWidgetSource} from 'sentry/views/dashboards/widgetBuilder/hooks/useDashboardWidgetSource';
import {useIsEditingWidget} from 'sentry/views/dashboards/widgetBuilder/hooks/useIsEditingWidget';
import {BuilderStateAction} from 'sentry/views/dashboards/widgetBuilder/hooks/useWidgetBuilderState';

import {SectionHeader} from './common/sectionHeader';
import {WidgetBuilderDescriptionField} from './descriptionField';

interface WidgetBuilderNameAndDescriptionProps {
  error?: Record<string, any>;
  setError?: (error: Record<string, any>) => void;
}

export function WidgetBuilderNameAndDescription({
  error,
  setError,
}: WidgetBuilderNameAndDescriptionProps) {
  const organization = useOrganization();
  const {state, dispatch} = useWidgetBuilderContext();
  const [isDescSelected, setIsDescSelected] = useState(state.description ? true : false);
  const isEditing = useIsEditingWidget();
  const source = useDashboardWidgetSource();
  const isTextWidget = state.displayType === DisplayType.TEXT;

  return (
    <Fragment>
      <SectionHeader
        title={t('Display Name')}
        tooltipText={t('This will appear in the header of your widget.')}
      />
      <Container paddingBottom="md">
        <InputGroup>
          <InputGroup.Input
            autoComplete="off"
            placeholder={t('Name')}
            title={t('Name')}
            aria-label={t('Name')}
            aria-invalid={!!error?.title}
            value={state.title}
            onChange={e => {
              // clear error once user starts typing
              if (error?.title) {
                setError?.({...error, title: undefined});
              }
              dispatch(
                {type: BuilderStateAction.SET_TITLE, payload: e.target.value},
                {debounceUrl: true}
              );
            }}
            onBlur={e => {
              dispatch({type: BuilderStateAction.SET_TITLE, payload: e.target.value});
              trackAnalytics('dashboards_views.widget_builder.change', {
                from: source,
                widget_type: state.dataset ?? '',
                builder_version: WidgetBuilderVersion.SLIDEOUT,
                field: 'title',
                value: '',
                new_widget: !isEditing,
                organization,
              });
            }}
          />
          {error?.title ? (
            <InputGroup.TrailingItems>
              <Tooltip
                position="bottom"
                offset={8}
                title={error.title}
                forceVisible
                skipWrapper
              >
                <PulsingIconWarning variant="danger" size="sm" />
              </Tooltip>
            </InputGroup.TrailingItems>
          ) : null}
        </InputGroup>
      </Container>
      {!isTextWidget && !isDescSelected && (
        <Button
          variant="link"
          aria-label={t('Add Description')}
          onClick={() => {
            setIsDescSelected(true);
          }}
        >
          {t('+ Add Description')}
        </Button>
      )}
      {!isTextWidget && isDescSelected && <WidgetBuilderDescriptionField />}
    </Fragment>
  );
}

const PulsingIconWarning = styled(IconWarning)`
  animation: ${() => pulse(1.15)} 1s ease infinite;
`;
