import {Button} from '@sentry/scraps/button';
import {withForm} from '@sentry/scraps/form';

import {t} from 'sentry/locale';
import {useDisableTransactionWidget} from 'sentry/views/dashboards/widgetBuilder/hooks/useDisableTransactionWidget';

import {widgetBuilderFormOptions} from './widgetBuilderForm';

export const SaveButton = withForm({
  ...widgetBuilderFormOptions,
  props: {} as {isEditing: boolean},
  render: function SaveButtonRender({form, isEditing}) {
    const disableTransactionWidget = useDisableTransactionWidget();

    // A plain button rather than a submit button, so pressing Enter in other
    // builder inputs (search, thresholds) doesn't save the widget.
    return (
      <form.Subscribe selector={formState => formState.isSubmitting}>
        {isSubmitting => (
          <Button
            variant="primary"
            onClick={() => form.handleSubmit()}
            busy={isSubmitting}
            disabled={disableTransactionWidget}
          >
            {isEditing ? t('Update Widget') : t('Add Widget')}
          </Button>
        )}
      </form.Subscribe>
    );
  },
});
