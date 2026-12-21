import {Fragment, useState} from 'react';

import {Button} from '@sentry/scraps/button';
import {withForm} from '@sentry/scraps/form';
import {Input} from '@sentry/scraps/input';
import {Container} from '@sentry/scraps/layout';

import {t} from 'sentry/locale';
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
import {widgetBuilderFormOptions} from './widgetBuilderForm';

export const WidgetBuilderNameAndDescription = withForm({
  ...widgetBuilderFormOptions,
  render: function WidgetBuilderNameAndDescriptionRender({form}) {
    const organization = useOrganization();
    const {state, dispatch} = useWidgetBuilderContext();
    const [isDescSelected, setIsDescSelected] = useState(
      state.description ? true : false
    );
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
          <form.AppField name="title">
            {field => (
              <field.Base<HTMLInputElement>>
                {baseProps => (
                  <Container flex={1}>
                    <Input
                      {...baseProps}
                      autoComplete="off"
                      placeholder={t('Name')}
                      aria-label={t('Name')}
                      value={field.state.value}
                      onChange={e => {
                        field.handleChange(e.target.value);
                        dispatch(
                          {type: BuilderStateAction.SET_TITLE, payload: e.target.value},
                          {debounceUrl: true}
                        );
                      }}
                      onBlur={e => {
                        baseProps.onBlur();
                        dispatch({
                          type: BuilderStateAction.SET_TITLE,
                          payload: e.target.value,
                        });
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
                  </Container>
                )}
              </field.Base>
            )}
          </form.AppField>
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
  },
});
