export function ensureSentenceEnd(sentence: string) {
  const trimmed = sentence.trim();
  return /[.!?…]["'”’)]*$/.test(trimmed) ? trimmed : `${trimmed}.`;
}

export function formatInvestigationSummary(
  summary?: string | null,
  summaryDescription?: string | null
) {
  // Seer writes the summary without a closing period and the description as
  // separate lines.
  return [summary ?? '', ...(summaryDescription ?? '').split('\n')]
    .map(sentence => sentence.trim())
    .filter(Boolean)
    .map(ensureSentenceEnd)
    .join(' ');
}

export interface SummaryFact {
  label: string;
  text: string;
}

// A short capitalized label, such as "Impact" or "Cause unconfirmed", then a colon.
const FACT_LINE = /^([A-Z][\w'’ -]{0,39}):\s+(\S.*)$/;

/**
 * Seer writes the description as one labeled fact per line ("Impact: …").
 * Returns null for older descriptions that aren't all labeled lines.
 */
export function parseSummaryFacts(summaryDescription?: string | null) {
  const lines = (summaryDescription ?? '')
    .split('\n')
    .map(line => line.trim())
    .filter(Boolean);
  const facts: SummaryFact[] = [];
  for (const line of lines) {
    const match = FACT_LINE.exec(line);
    if (!match) {
      return null;
    }
    const [, label = '', text = ''] = match;
    facts.push({label: label.trim(), text: ensureSentenceEnd(text)});
  }
  return facts.length > 0 ? facts : null;
}
