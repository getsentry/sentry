# Sentry for Agents

{% if has_handoff_code -%}
The user started this handoff in Sentry. The command below installs or updates the
Sentry CLI and starts sign-in. If the CLI asks the user to approve sign-in, share the
approval link and code it prints with the user. Let the command keep running while the
user approves in their browser. Follow the setup instructions the CLI prints after
sign-in succeeds.

Run the command for your shell once.

{{ unix_installer }}

{{ windows_installer }}

If setup fails, follow the CLI's recovery guidance.
{% else -%}
The user started this handoff in Sentry and gave you a one-time handoff code. The command
below installs or updates the Sentry CLI and starts sign-in. If the CLI asks the user to
approve sign-in, share the approval link and code it prints with the user. Let the command
keep running while the user approves in their browser. Follow the setup instructions the
CLI prints after sign-in succeeds.

Replace HANDOFF_CODE with the handoff code and run the command for your shell once.

{{ unix_installer }}

{{ windows_installer }}

If the user didn't give you a handoff code, ask them to copy the prompt from Sentry again.
If setup fails, follow the CLI's recovery guidance.
{% endif -%}
