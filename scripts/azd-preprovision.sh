#!/bin/sh
set -eu

fail() {
    printf 'azd preprovision: %s\n' "$1" >&2
    exit 1
}

require_guid() {
    if ! printf '%s' "$2" | grep -Eq '^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$'; then
        fail "$1 must be configured with a valid identifier in the selected azd environment."
    fi
}

[ -n "${AZURE_ENV_NAME:-}" ] || fail "Create and select an azd environment first."
[ -n "${AZURE_LOCATION:-}" ] || fail "Set AZURE_LOCATION explicitly."
[ -n "${AZURE_RESOURCE_GROUP:-}" ] || fail "Set AZURE_RESOURCE_GROUP to the dedicated test resource group."
require_guid AZURE_SUBSCRIPTION_ID "${AZURE_SUBSCRIPTION_ID:-}"
require_guid AZURE_TENANT_ID "${AZURE_TENANT_ID:-}"
require_guid EMAIL_INTAKE_API_CLIENT_ID "${EMAIL_INTAKE_API_CLIENT_ID:-}"
require_guid EMAIL_INTAKE_REVIEW_CLIENT_ID "${EMAIL_INTAKE_REVIEW_CLIENT_ID:-}"

case "${EMAIL_INTAKE_PUBLIC_API_ENABLED-false}" in
    true|false) ;;
    *) fail "EMAIL_INTAKE_PUBLIC_API_ENABLED must be true or false." ;;
esac

case "${CLAIMS_DESK_ENABLED-true}" in
    true)
        require_guid CLAIMS_API_CLIENT_ID "${CLAIMS_API_CLIENT_ID:-}"
        require_guid PORTAL_OIDC_CLIENT_ID "${PORTAL_OIDC_CLIENT_ID:-}"
        [ "${EMAIL_INTAKE_REVIEW_CLIENT_ID}" = "${PORTAL_OIDC_CLIENT_ID}" ] || fail "The FNOL allowed reviewer must be the approved portal client."
        [ "${EMAIL_INTAKE_PUBLIC_API_ENABLED-false}" = false ] || fail "The full portal deployment requires private FNOL ingress."
        ;;
    false) ;;
    *) fail "CLAIMS_DESK_ENABLED must be true or false." ;;
esac

printf 'azd environment and reviewer authentication settings validated; mailbox intake remains disabled.\n'
