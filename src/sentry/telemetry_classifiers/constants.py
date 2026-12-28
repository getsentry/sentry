# Every result attribute is stored and written to EAP under this prefix.
RESULT_ATTRIBUTE_PREFIX = "sentry.enrichment."

# Classifier model input is cut to this many characters, keeping the newest content.
MAX_INPUT_CHARS = 32_000

SEER_TIMEOUT_SECONDS = 20

# Lowest probability that counts as a match, unless a prebuilt classifier sets its own.
DEFAULT_BINARY_THRESHOLD = 0.8

# Seer's one-shot for all custom classifiers. The question is sent along with the events.
CUSTOM_CLASSIFIER_KEY = "telemetry_classifier_custom"
