import {withForm} from '@sentry/scraps/form';

import {t} from 'sentry/locale';
import {customPromptFormOptions} from 'sentry/views/classifiers/hooks/useCustomPromptForm';

export const CustomPromptField = withForm({
  ...customPromptFormOptions,
  render: function CustomPromptFieldRender({form}) {
    return (
      <form.AppForm form={form}>
        <form.AppField name="naturalLanguagePrompt">
          {field => (
            <field.Layout.Stack
              label={t('Custom prompt')}
              hintText={t(
                'Ask one yes or no question about the conversation. Say what should count as a match.'
              )}
              required
            >
              <field.TextArea
                autosize
                rows={3}
                maxRows={10}
                placeholder={t('For example: The user asks for a refund')}
                value={field.state.value}
                onChange={field.handleChange}
              />
            </field.Layout.Stack>
          )}
        </form.AppField>
      </form.AppForm>
    );
  },
});
