// The DOM lib types DOMParser as string-only, so this overload lets sanitized
// TrustedHTML reach it without an assertion.
interface DOMParser {
  parseFromString(string: TrustedHTML, type: DOMParserSupportedType): Document;
}
