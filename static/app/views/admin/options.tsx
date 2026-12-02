import type * as React from 'react';
import {z} from 'zod';

import {Stack} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';

import {t, tct} from 'sentry/locale';
import {ConfigStore} from 'sentry/stores/configStore';

export type OptionValue = string | boolean;

/**
 * Field metadata the `/internal/options/` endpoint returns for each option.
 */
type OptionFieldMeta = {
  allowEmpty: boolean;
  disabled: boolean;
  isSet: boolean;
  required: boolean;
  disabledReason?: string | null;
};

/**
 * One option as the `/internal/options/` endpoint returns it.
 */
export type OptionResponse = {
  field: OptionFieldMeta;
  value?: OptionValue | number | null;
};

type BaseOptionDefinition = {
  label: React.ReactNode;
  help?: React.ReactNode;
  placeholder?: string;
  /**
   * Marks the option as required even when the backend allows an empty value.
   */
  required?: boolean;
};

export type OptionDefinition =
  | (BaseOptionDefinition & {defaultValue: () => boolean; type: 'boolean'})
  | (BaseOptionDefinition & {type: 'text' | 'email' | 'url'; defaultValue?: () => string})
  | (BaseOptionDefinition & {
      choices: Array<[value: string, label: string]>;
      type: 'radio';
      defaultValue?: () => string;
    });

// Ordered by display order
const definitions = {
  'system.url-prefix': {
    type: 'url',
    label: t('Root URL'),
    placeholder: 'https://sentry.example.com',
    help: t('The root web address which is used to communicate with the Sentry backend.'),
    defaultValue: () => `${document.location.protocol}//${document.location.host}`,
  },
  'system.admin-email': {
    label: t('Admin Email'),
    placeholder: 'admin@example.com',
    help: t('The technical contact for this Sentry installation.'),
    type: 'email',
    defaultValue: () => ConfigStore.get('user').email,
  },
  'system.support-email': {
    label: t('Support Email'),
    placeholder: 'support@example.com',
    help: t('The support contact for this Sentry installation.'),
    type: 'email',
    defaultValue: () => ConfigStore.get('user').email,
  },
  'system.security-email': {
    label: t('Security Email'),
    placeholder: 'security@example.com',
    help: t('The security contact for this Sentry installation.'),
    type: 'email',
    defaultValue: () => ConfigStore.get('user').email,
  },
  'auth.allow-registration': {
    label: t('Allow Registration'),
    help: t('Allow anyone to create an account and access this Sentry installation.'),
    type: 'boolean',
    defaultValue: () => false,
  },
  'auth.ip-rate-limit': {
    type: 'text',
    label: t('IP Rate Limit'),
    placeholder: 'e.g. 10',
    help: t(
      'The maximum number of times an authentication attempt may be made by a single IP address in a 60 second window.'
    ),
  },
  'auth.user-rate-limit': {
    type: 'text',
    label: t('User Rate Limit'),
    placeholder: 'e.g. 10',
    help: t(
      'The maximum number of times an authentication attempt may be made against a single account in a 60 second window.'
    ),
  },
  'api.rate-limit.org-create': {
    type: 'text',
    label: t('Organization Creation Rate Limit'),
    placeholder: 'e.g. 5',
    help: t(
      'The maximum number of organizations which may be created by a single account in a one hour window.'
    ),
  },
  'beacon.anonymous': {
    label: 'Usage Statistics',
    type: 'radio',
    required: true,
    defaultValue: () => 'false',
    // yes and no are inverted here due to the nature of this configuration
    choices: [
      ['false', t('Send my contact information along with usage statistics')],
      ['true', t('Please keep my usage information anonymous')],
    ],
    help: tct(
      'If enabled, any stats reported to sentry.io will exclude identifying information (such as your administrative email address). By anonymizing your installation the Sentry team will be unable to contact you about security updates. For more information on what data is sent to Sentry, see the [link:documentation]. Note: This is separate from error-reporting for the self-hosted installer. The data reported to the beacon only includes usage stats from your running self-hosted instance.',
      {link: <ExternalLink href="https://develop.sentry.dev/self-hosted/" />}
    ),
  },
  'beacon.record_cpu_ram_usage': {
    label: 'RAM/CPU usage',
    type: 'radio',
    required: true,
    defaultValue: () => 'true',
    choices: [
      [
        'true',
        t(
          'Yes, I would love to help Sentry developers improve the experience of self-hosted by sending CPU/RAM usage'
        ),
      ],
      ['false', t('No, I would prefer to keep CPU/RAM usage private')],
    ],
    help: tct(
      `Recording CPU/RAM usage will greatly help our development team understand how self-hosted sentry
      is being typically used, and to keep track of improvements that we hope to bring you in the future.`,
      {link: <ExternalLink href="https://sentry.io/privacy/" />}
    ),
  },
  'mail.from': {
    label: t('Email From'),
    type: 'email',
    defaultValue: () => `sentry@${document.location.hostname}`,
    help: t('Email address to be used in From for all outbound email.'),
  },
  'mail.host': {
    type: 'text',
    label: t('SMTP Host'),
    placeholder: 'localhost',
    defaultValue: () => 'localhost',
  },
  'mail.port': {
    type: 'text',
    label: t('SMTP Port'),
    placeholder: '25',
    defaultValue: () => '25',
  },
  'mail.username': {type: 'text', label: t('SMTP Username'), defaultValue: () => ''},
  'mail.password': {
    type: 'text',
    label: t('SMTP Password'),
    // TODO(mattrobenolt): We don't want to use a real password field unless
    // there's a way to reveal it. Without being able to see the password, it's
    // impossible to confirm if it's right.
    // component: PasswordField,
    defaultValue: () => '',
  },
  'mail.use-tls': {
    label: t('Use STARTTLS? (exclusive with SSL)'),
    type: 'boolean',
    defaultValue: () => false,
  },
  'mail.use-ssl': {
    label: t('Use SSL? (exclusive with STARTTLS)'),
    type: 'boolean',
    defaultValue: () => false,
  },
} satisfies Record<string, OptionDefinition>;

export type OptionKey = keyof typeof definitions;

type OptionSection = {key: string; options: OptionKey[]; heading?: string};

/**
 * Sections of the install wizard, in display order.
 */
export const sections: OptionSection[] = [
  {
    key: 'system',
    options: [
      'system.url-prefix',
      'system.admin-email',
      'system.support-email',
      'system.security-email',
    ],
  },
  {
    key: 'mail',
    heading: t('Outbound email'),
    options: [
      'mail.from',
      'mail.host',
      'mail.port',
      'mail.username',
      'mail.password',
      'mail.use-tls',
      'mail.use-ssl',
    ],
  },
  {
    key: 'auth',
    heading: t('Authentication'),
    options: ['auth.allow-registration', 'auth.ip-rate-limit', 'auth.user-rate-limit'],
  },
  {
    key: 'beacon',
    heading: t('Beacon'),
    options: ['beacon.anonymous', 'beacon.record_cpu_ram_usage'],
  },
];

export function getOption(key: OptionKey): OptionDefinition {
  return definitions[key];
}

export function isOptionRequired(definition: OptionDefinition, field: OptionFieldMeta) {
  return Boolean(definition.required || (field.required && !field.allowEmpty));
}

/**
 * The form value for an option: its stored value, falling back to the
 * definition's default.
 */
export function getOptionInitialValue(
  definition: OptionDefinition,
  option: OptionResponse
): OptionValue | undefined {
  const value = option.value ?? definition.defaultValue?.();
  if (definition.type === 'boolean') {
    return Boolean(value);
  }
  return value === undefined ? undefined : String(value);
}

/**
 * Option keys contain dots, which the form treats as nested paths.
 */
export function toFieldName(key: string) {
  return key.replaceAll('.', '_');
}

function getStringFormatSchema(type: 'text' | 'email' | 'url' | 'radio') {
  switch (type) {
    case 'url':
      return z.url({protocol: /^https?$/, error: t('Enter a valid HTTP or HTTPS URL')});
    case 'email':
      return z.email({
        pattern: z.regexes.html5Email,
        error: t('Enter a valid email address'),
      });
    case 'text':
      return z.string().min(1, t('Enter a value'));
    case 'radio':
      return z.string().min(1, t('Select an option'));
  }
}

export function getOptionSchema(
  definition: OptionDefinition,
  required: boolean
): z.ZodType<OptionValue | undefined, OptionValue | undefined> {
  if (definition.type === 'boolean') {
    return z.boolean();
  }
  const format = getStringFormatSchema(definition.type);
  if (!required) {
    return format.or(z.literal('')).optional();
  }
  // An empty required value fails the format check, so it shows the format's
  // message instead of a generic one.
  return z
    .string()
    .optional()
    .transform(value => value?.trim() ?? '')
    .pipe(format);
}

type LayoutProps = {
  children: React.ReactNode;
  label: React.ReactNode;
  hintText?: React.ReactNode;
  required?: boolean;
};

/**
 * The parts of a Scraps form field (from `form.AppField` or `AutoSaveForm`)
 * that an option needs.
 */
type OptionFieldApi = {
  Input: (props: {
    onChange: (value: string) => void;
    value: string;
    disabled?: boolean | string;
    placeholder?: string;
    type?: 'text' | 'email' | 'url';
  }) => React.ReactNode;
  Layout: {
    Row: (props: LayoutProps) => React.ReactNode;
    Stack: (props: LayoutProps) => React.ReactNode;
  };
  RadioGroup: (props: {
    children: (components: {
      Item: (props: {children: React.ReactNode; value: string}) => React.JSX.Element;
    }) => React.ReactNode;
    onChange: (value: string) => void;
    value: string;
    disabled?: boolean | string;
  }) => React.ReactNode;
  Switch: (props: {
    checked: boolean;
    onChange: (value: boolean) => void;
    disabled?: boolean | string;
  }) => React.ReactNode;
  handleChange: (value: OptionValue) => void;
  state: {value: OptionValue | undefined};
};

type OptionFieldConfig = {
  definition: OptionDefinition;
  required: boolean;
  disabled?: boolean | string;
};

/**
 * Builds the render function for an option's `form.AppField` or `AutoSaveForm`,
 * so the install wizard and admin settings render options the same way.
 */
export function renderOptionField({definition, required, disabled}: OptionFieldConfig) {
  return function renderField(field: OptionFieldApi) {
    const value = field.state.value;
    const stringValue = typeof value === 'string' ? value : '';

    switch (definition.type) {
      case 'boolean':
        return (
          <field.Layout.Row
            label={definition.label}
            hintText={definition.help}
            required={required}
          >
            <field.Switch
              checked={value === true}
              onChange={field.handleChange}
              disabled={disabled}
            />
          </field.Layout.Row>
        );
      case 'radio':
        // Radio options have long labels, so they stack below the label instead
        // of sharing a row with it.
        return (
          <field.Layout.Stack
            label={definition.label}
            hintText={definition.help}
            required={required}
          >
            <field.RadioGroup
              value={stringValue}
              onChange={field.handleChange}
              disabled={disabled}
            >
              {({Item}) => (
                <Stack gap="sm">
                  {definition.choices.map(([choice, choiceLabel]) => (
                    <Item key={choice} value={choice}>
                      {choiceLabel}
                    </Item>
                  ))}
                </Stack>
              )}
            </field.RadioGroup>
          </field.Layout.Stack>
        );
      case 'text':
      case 'email':
      case 'url':
        return (
          <field.Layout.Row
            label={definition.label}
            hintText={definition.help}
            required={required}
          >
            <field.Input
              type={definition.type}
              placeholder={definition.placeholder}
              value={stringValue}
              onChange={field.handleChange}
              disabled={disabled}
            />
          </field.Layout.Row>
        );
    }
  };
}
