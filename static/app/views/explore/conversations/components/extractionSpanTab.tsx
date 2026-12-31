import {useState} from 'react';

import {t} from 'sentry/locale';
import {
  ExtractionAttachedFiles,
  ExtractionResults,
  ExtractionSource,
} from 'sentry/views/insights/pages/agents/components/extractionContent';
import {
  getAttachedFilesLabel,
  getExtractionRows,
  type Extraction,
} from 'sentry/views/insights/pages/agents/utils/extraction';

import {
  getRawSections,
  PrettyRawToggle,
  Sections,
  type SectionProps,
} from './evaluationSpanTab';
import {EmptySpanTab} from './spanTabContent';

export function ExtractionTab({extraction}: {extraction: Extraction}) {
  const [showRaw, setShowRaw] = useState(false);
  const [hoveredKeys, setHoveredKeys] = useState<string[] | null>(null);
  const {input, answers, source, rawInput, rawOutput} = extraction;

  if (!rawInput && !rawOutput) {
    return <EmptySpanTab message={t('No extraction for this span')} />;
  }

  const isInputUnreadable = Boolean(rawInput) && !input;
  const isOutputUnreadable = Boolean(rawOutput) && !answers;
  if (isInputUnreadable || isOutputUnreadable) {
    return <Sections sections={getRawSections(rawInput, rawOutput, false)} />;
  }

  const toggle = <PrettyRawToggle showRaw={showRaw} onChange={setShowRaw} />;
  if (showRaw) {
    return (
      <Sections sections={getRawSections(rawInput, rawOutput, true)} toggle={toggle} />
    );
  }

  const sections: SectionProps[] = [];
  if (source) {
    sections.push({
      title: t('Source'),
      children: (
        <ExtractionSource
          source={source}
          answers={answers}
          activeKeys={hoveredKeys}
          onHoverKeys={setHoveredKeys}
        />
      ),
    });
  }
  const attachedFiles = getAttachedFilesLabel(input);
  if (attachedFiles) {
    sections.push({
      title: t('Attached Files'),
      children: <ExtractionAttachedFiles label={attachedFiles} />,
    });
  }
  const rows = getExtractionRows(input?.fields, answers);
  if (rows.length > 0) {
    sections.push({
      title: t('Results'),
      children: (
        <ExtractionResults
          rows={rows}
          source={source}
          activeKeys={hoveredKeys}
          onHoverKeys={setHoveredKeys}
        />
      ),
    });
  }

  if (sections.length === 0) {
    return <Sections sections={getRawSections(rawInput, rawOutput, false)} />;
  }

  return <Sections sections={sections} toggle={toggle} />;
}
