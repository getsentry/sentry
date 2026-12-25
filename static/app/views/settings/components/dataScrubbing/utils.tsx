import {t} from 'sentry/locale';

import {
  AllowedDataScrubbingDatasets,
  MethodType,
  RuleType,
  SourceSuggestionType,
  type Rule,
  type SourceSuggestion,
} from './types';

export function getRuleLabel(type: RuleType) {
  switch (type) {
    case RuleType.ANYTHING:
      return t('Anything');
    case RuleType.IMEI:
      return t('IMEI numbers');
    case RuleType.MAC:
      return t('MAC addresses');
    case RuleType.EMAIL:
      return t('Email addresses');
    case RuleType.PEMKEY:
      return t('PEM keys');
    case RuleType.URLAUTH:
      return t('Auth in URLs');
    case RuleType.USSSN:
      return t('US social security numbers');
    case RuleType.USER_PATH:
      return t('Usernames in filepaths');
    case RuleType.UUID:
      return t('UUIDs');
    case RuleType.CREDITCARD:
      return t('Credit card numbers');
    case RuleType.PASSWORD:
      return t('Password fields');
    case RuleType.IP:
      return t('IP addresses');
    case RuleType.PATTERN:
      return t('Regex matches');
    default:
      return '';
  }
}

export function getMethodLabel(type: MethodType) {
  switch (type) {
    case MethodType.MASK:
      return {label: t('Mask'), description: t('Replace with ****')};
    case MethodType.HASH:
      return {label: t('Hash'), description: t('Replace with DEADBEEF')};
    case MethodType.REMOVE:
      return {label: t('Remove'), description: t('Replace with null')};
    case MethodType.REPLACE:
      return {label: t('Replace'), description: t('Replace with Placeholder')};
    default:
      return {label: ''};
  }
}

/**
 * Short label for use in the rule descriptions
 */
function getDatasetLabel(dataset: AllowedDataScrubbingDatasets) {
  const labelMap: Record<AllowedDataScrubbingDatasets, string> = {
    [AllowedDataScrubbingDatasets.DEFAULT]: t('Events'),
    [AllowedDataScrubbingDatasets.LOGS]: t('Logs'),
    [AllowedDataScrubbingDatasets.METRICS]: t('Application Metrics'),
  };
  return labelMap[dataset];
}

/**
 * For use in the datascrubbing modal's dataset selector
 */
export function getDatasetLabelLong(dataset: AllowedDataScrubbingDatasets) {
  const labelMap: Record<AllowedDataScrubbingDatasets, string> = {
    [AllowedDataScrubbingDatasets.DEFAULT]: t('Errors, Transactions, Attachments'),
    [AllowedDataScrubbingDatasets.LOGS]: t('Logs'),
    [AllowedDataScrubbingDatasets.METRICS]: t('Application Metrics'),
  };
  return labelMap[dataset];
}

export const binarySuggestions: SourceSuggestion[] = [
  {type: SourceSuggestionType.BINARY, value: '&&'},
  {type: SourceSuggestionType.BINARY, value: '||'},
];

export const unarySuggestions: SourceSuggestion[] = [
  {type: SourceSuggestionType.UNARY, value: '!'},
];

export const valueSuggestions: SourceSuggestion[] = [
  {
    type: SourceSuggestionType.VALUE,
    value: '**',
    description: t('all default PII fields'),
  },
  {
    type: SourceSuggestionType.VALUE,
    value: 'password',
    description: t('fields named "password"'),
  },
  {
    type: SourceSuggestionType.VALUE,
    value: '$error.value',
    description: t('the exception value'),
  },
  {
    type: SourceSuggestionType.VALUE,
    value: '$message',
    description: t('the message on logentry'),
  },
  {
    type: SourceSuggestionType.VALUE,
    value: 'extra.MyValue',
    description: t('the key "MyValue" in "Additional Data"'),
  },
  {
    type: SourceSuggestionType.VALUE,
    value: 'extra.**',
    description: t('everything in "Additional Data"'),
  },
  {
    type: SourceSuggestionType.VALUE,
    value: '$http.headers.x-custom-token',
    description: t('the X-Custom-Token HTTP header'),
  },
  {
    type: SourceSuggestionType.VALUE,
    value: '$user.ip_address',
    description: t('the user IP address'),
  },
  {
    type: SourceSuggestionType.VALUE,
    value: '$frame.vars.foo',
    description: t('the local variable "foo"'),
  },
  {
    type: SourceSuggestionType.VALUE,
    value: 'contexts.device.timezone',
    description: t('the timezone in the device context'),
  },
  {
    type: SourceSuggestionType.VALUE,
    value: 'tags.server_name',
    description: t('the tag "server_name"'),
  },
  {
    type: SourceSuggestionType.VALUE,
    value: '$attachments.**',
    description: t('all attachments'),
  },
  {
    type: SourceSuggestionType.VALUE,
    value: "$attachments.'logfile.txt'",
    description: t('all attachments named "logfile.txt"'),
  },
  {
    type: SourceSuggestionType.VALUE,
    value: '$minidump',
    description: t('the entire minidump of a native crash report'),
  },
  {
    type: SourceSuggestionType.VALUE,
    value: '$minidump.heap_memory',
    description: t('the heap memory region in a native crash report'),
  },
  {
    type: SourceSuggestionType.VALUE,
    value: 'code_file',
    description: t('the pathname of a code module in a native crash report'),
  },
  {
    type: SourceSuggestionType.VALUE,
    value: 'debug_file',
    description: t('the pathname of a debug module in a native crash report'),
  },
];

export function getRuleDescription(rule: Rule) {
  const {method, type} = rule;
  const {dataset, source: sourceLabel} = parseRuleSource(rule.source);
  const methodLabel = getMethodLabel(method);
  const typeLabel = getRuleLabel(type);
  const datasetLabel = getDatasetLabel(dataset);

  const descriptionDetails: string[] = [];

  if (dataset !== AllowedDataScrubbingDatasets.DEFAULT) {
    descriptionDetails.push(`[${datasetLabel}]`);
  }

  descriptionDetails.push(`[${methodLabel.label}]`);

  descriptionDetails.push(
    rule.type === RuleType.PATTERN ? `[${rule.pattern}]` : `[${typeLabel}]`
  );

  if (rule.method === MethodType.REPLACE && rule.placeholder) {
    descriptionDetails.push(`with [${rule.placeholder}]`);
  }

  return `${descriptionDetails.join(' ')} ${t('from')} [${sourceLabel}]`;
}

// Only a single attribute can be edited in the picker. Keep compound selectors intact.
export function parseRuleSource(source: string): {
  dataset: AllowedDataScrubbingDatasets;
  source: string;
} {
  if (source === '$log.body') {
    return {dataset: AllowedDataScrubbingDatasets.LOGS, source: 'message'};
  }

  const match = /^\$(log|trace_metric)\.attributes\.'((?:[^']|'')+)'\.value$/.exec(
    source
  );
  if (match?.[2]) {
    return {
      dataset:
        match[1] === 'log'
          ? AllowedDataScrubbingDatasets.LOGS
          : AllowedDataScrubbingDatasets.METRICS,
      source: match[2].replaceAll("''", "'"),
    };
  }

  return {dataset: AllowedDataScrubbingDatasets.DEFAULT, source};
}

export function serializeRuleSource(
  dataset: AllowedDataScrubbingDatasets,
  source: string
): string {
  // Relay escapes a single quote inside a quoted key by doubling it.
  const key = source.replaceAll("'", "''");
  switch (dataset) {
    case AllowedDataScrubbingDatasets.DEFAULT:
      return source;
    case AllowedDataScrubbingDatasets.LOGS:
      return source === 'message' ? '$log.body' : `$log.attributes.'${key}'.value`;
    case AllowedDataScrubbingDatasets.METRICS:
      return `$trace_metric.attributes.'${key}'.value`;
  }
}
