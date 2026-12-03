import {IconCopy} from '@sentry/icons/copy';

import {Button} from '@sentry/scraps/button';
import {Tooltip} from '@sentry/scraps/tooltip';

import {stepsToMarkdown} from 'sentry/components/onboarding/utils/stepsToMarkdown';
import {t} from 'sentry/locale';
import {copyToClipboard} from 'sentry/utils/useCopyToClipboard';

import {useAuthToken} from './authTokenGenerator';
import {useTabSelectionsMap} from './selectedCodeTabContext';
import type {OnboardingStep} from './types';

interface CopyMarkdownButtonProps {
  getMarkdown: () => string;
  source: string;
  borderless?: boolean;
  label?: string;
  onCopy?: () => void;
  /** Sent as `project_id` with the copy-as-markdown analytics event. */
  projectId?: string;
  title?: string;
  /** Identifies the SCM or legacy experience for copy-as-markdown analytics. */
  variant?: 'scm' | 'legacy';
}

/**
 * A standalone "Copy as Markdown" button with tooltip and analytics tracking.
 * Accepts a `getMarkdown` callback to produce the clipboard content.
 *
 * Use this directly when you already have a markdown-producing function
 * (e.g. innerHTML-based conversion in crons guides). For onboarding-step
 * surfaces that need tab-selection and auth-token context, use
 * `OnboardingCopyMarkdownButton` instead.
 */
export function CopyMarkdownButton({
  getMarkdown,
  source,
  borderless,
  onCopy,
  projectId,
  title,
  label,
  variant,
}: CopyMarkdownButtonProps) {
  return (
    <Tooltip
      title={
        title ??
        t(
          'Copies all steps and code examples as Markdown, optimized for use with an LLM.'
        )
      }
      position="auto"
    >
      <Button
        variant={borderless ? 'transparent' : undefined}
        icon={<IconCopy />}
        analyticsEventKey="setup_guide.copy_as_markdown"
        analyticsEventName="Setup Guide: Copy as Markdown"
        analyticsParams={{
          format: 'markdown',
          source,
          ...(variant ? {variant} : {}),
          ...(projectId ? {project_id: projectId} : {}),
        }}
        onClick={() => {
          copyToClipboard(getMarkdown());
          onCopy?.();
        }}
        size="xs"
      >
        {label ?? t('Copy instructions')}
      </Button>
    </Tooltip>
  );
}

interface OnboardingCopyMarkdownButtonProps {
  source: string;
  steps: OnboardingStep[];
  borderless?: boolean;
  onCopy?: () => void;
  /**
   * Optional markdown content to append after the steps. Use this to
   * include additional context or instructions (e.g. a decision tree for
   * manual instrumentation) that should be part of the copied output but are
   * not represented as onboarding steps.
   */
  postamble?: string;
  /** Sent as `project_id` with the copy-as-markdown analytics event. */
  projectId?: string;
  /** Identifies the SCM or legacy experience for copy-as-markdown analytics. */
  variant?: 'scm' | 'legacy';
}

/**
 * A "Copy to Markdown" button pre-wired for onboarding steps. Reads
 * registered tab selections and the auth token at click time.
 */
export function OnboardingCopyMarkdownButton({
  steps,
  source,
  borderless,
  postamble,
  onCopy,
  projectId,
  variant,
}: OnboardingCopyMarkdownButtonProps) {
  const authToken = useAuthToken();
  const tabSelectionsMap = useTabSelectionsMap();

  const getMarkdown = () => {
    try {
      const stepsMarkdown = stepsToMarkdown(steps, {tabSelectionsMap, authToken});

      if (!postamble) {
        return stepsMarkdown;
      }

      return `${stepsMarkdown}\n\n---\n\n${postamble}`;
    } catch {
      return '';
    }
  };

  return (
    <CopyMarkdownButton
      getMarkdown={getMarkdown}
      source={source}
      borderless={borderless}
      onCopy={onCopy}
      projectId={projectId}
      variant={variant}
    />
  );
}
