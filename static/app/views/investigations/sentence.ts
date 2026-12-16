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
