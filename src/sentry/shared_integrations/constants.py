ERR_INTERNAL = (
    "An internal error occurred with the integration and the Sentry team has been notified"
)

ERR_UNAUTHORIZED = "Unauthorized: either your access token was invalid or you do not have access"

ERR_UNSUPPORTED_RESPONSE_TYPE = "An unsupported response type was returned: {content_type}"

ERR_HTML_RESPONSE = (
    "{provider} returned a web page instead of an API response. Check that Sentry can reach "
    "your {provider} instance without signing in."
)
