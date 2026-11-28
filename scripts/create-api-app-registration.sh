#!/bin/sh
# Creates or updates the dedicated single-tenant Entra API registration that protects
# the email-intake Function API (infra/README.md). Safe to re-run. It creates no client
# secret, no Microsoft Graph or mailbox permission and no tenant policy change.
set -eu
set -f

AZURE_CLI_APP_ID=04b07795-8ddb-461a-bbee-02f9e1bf7b46
SCOPE_VALUE=access_as_user
ROLE_VALUE=Claims.Reviewer
GRAPH=https://graph.microsoft.com/v1.0
# Replication delays or throttling, not deterministic validation/authorization failures.
TRANSIENT='not ?found|not exist|does not reference a valid|too many requests|service ?unavailable|timed out'
ROOT=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)

usage() {
    cat <<'EOF'
Usage: sh scripts/create-api-app-registration.sh [options]

Creates or updates the single-tenant Entra API registration for the email-intake
Function API. Sign in first with: az login --tenant <tenant-id>

Options:
  --tenant-id ID       Target tenant. Defaults to AZURE_TENANT_ID or the --azd-env value.
  --azd-env NAME       Read AZURE_TENANT_ID from, and write the client IDs to, this azd environment.
  --display-name NAME  App registration name. Default: email-intake-api-dev
  --reviewer USER      UPN or object ID to assign Claims.Reviewer. Repeatable.
                       Default: the signed-in user.
  --caller-app-id ID   Preauthorized calling application.
                       Default: Microsoft Azure CLI (04b07795-8ddb-461a-bbee-02f9e1bf7b46)
  -h, --help           Show this help.
EOF
}

fail() {
    printf 'create-api-app-registration: %s\n' "$1" >&2
    exit 1
}

require_guid() {
    if ! printf '%s' "$2" | grep -Eq '^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$'; then
        fail "$1 must be a valid identifier."
    fi
}

new_guid() {
    if command -v uuidgen >/dev/null 2>&1; then
        uuidgen | tr 'A-F' 'a-f'
    elif [ -r /proc/sys/kernel/random/uuid ]; then
        cat /proc/sys/kernel/random/uuid
    else
        python3 -c 'import uuid; print(uuid.uuid4())'
    fi
}

# Entra replicates new objects asynchronously, so a just-created object can briefly be missing.
retry() {
    retry_attempt=1
    until retry_output=$("$@" 2>"$err_file"); do
        if [ "$retry_attempt" -ge 12 ] || ! grep -Eqi "$TRANSIENT" "$err_file"; then
            cat "$err_file" >&2
            return 1
        fi
        sleep 10
        retry_attempt=$((retry_attempt + 1))
    done
    if [ -n "$retry_output" ]; then
        printf '%s\n' "$retry_output"
    fi
}

run_azd() {
    AZD_SKIP_UPDATE_CHECK=true azd "$@" --environment "$azd_env" --cwd "$ROOT"
}

application_patch() {
    cat <<EOF
{
  "identifierUris": ["api://$app_id"],
  "appRoles": [{
    "id": "$role_id",
    "value": "$ROLE_VALUE",
    "displayName": "Claims reviewer",
    "description": "Review email-intake cases and record handler decisions.",
    "allowedMemberTypes": ["User"],
    "isEnabled": true
  }],
  "api": {
    "requestedAccessTokenVersion": 2,
    "oauth2PermissionScopes": [{
      "id": "$scope_id",
      "value": "$SCOPE_VALUE",
      "type": "User",
      "isEnabled": true,
      "adminConsentDisplayName": "Access the email-intake API",
      "adminConsentDescription": "Allows the app to call the email-intake case API as the signed-in reviewer.",
      "userConsentDisplayName": "Access the email-intake API",
      "userConsentDescription": "Allows the app to call the email-intake case API on your behalf."
    }],
    "preAuthorizedApplications": $1
  }
}
EOF
}

tenant_id=
azd_env=
display_name=email-intake-api-dev
caller_app_id=$AZURE_CLI_APP_ID
reviewers=

while [ "$#" -gt 0 ]; do
    case $1 in
        -h|--help) usage; exit 0 ;;
        --tenant-id|--azd-env|--display-name|--reviewer|--caller-app-id)
            [ "$#" -ge 2 ] || fail "$1 requires a value."
            case $1 in
                --tenant-id) tenant_id=$2 ;;
                --azd-env) azd_env=$2 ;;
                --display-name) display_name=$2 ;;
                --reviewer) reviewers="$reviewers $2" ;;
                --caller-app-id) caller_app_id=$2 ;;
            esac
            shift 2 ;;
        *) fail "Unknown argument: $1 (see --help)." ;;
    esac
done

[ -n "$tenant_id" ] || tenant_id=${AZURE_TENANT_ID:-}
azd_tenant=
if [ -n "$azd_env" ]; then
    command -v azd >/dev/null 2>&1 || fail "azd is required for --azd-env."
    # azd env set would silently create a missing environment, so require it explicitly.
    run_azd env get-values >/dev/null 2>&1 \
        || fail "azd environment '$azd_env' was not found. Create it with azd env new first."
    azd_tenant=$(run_azd env get-value AZURE_TENANT_ID 2>/dev/null) || azd_tenant=
    if [ -z "$tenant_id" ]; then
        tenant_id=$azd_tenant
    elif [ -n "$azd_tenant" ] && [ "$azd_tenant" != "$tenant_id" ]; then
        fail "The tenant ID does not match AZURE_TENANT_ID in azd environment '$azd_env'."
    fi
fi

[ -n "$tenant_id" ] || fail "Set --tenant-id, AZURE_TENANT_ID or an azd environment AZURE_TENANT_ID."
require_guid "The tenant ID" "$tenant_id"
require_guid "--caller-app-id" "$caller_app_id"
case $display_name in
    ''|*[!A-Za-z0-9._\ -]*) fail "--display-name may contain only letters, digits, spaces, '.', '_' and '-'." ;;
esac

command -v az >/dev/null 2>&1 || fail "Azure CLI (az) is required."
signed_in_tenant=$(az account show --query tenantId -o tsv) || fail "Sign in first: az login --tenant $tenant_id"
[ "$signed_in_tenant" = "$tenant_id" ] \
    || fail "Azure CLI is signed in to a different tenant. Run: az login --tenant $tenant_id"

err_file=$(mktemp)
trap 'rm -f "$err_file"' EXIT
trap 'exit 130' INT TERM

reviewer_ids=
if [ -z "$reviewers" ]; then
    reviewer_ids=$(az ad signed-in-user show --query id -o tsv) \
        || fail "Could not resolve the signed-in user. Pass --reviewer <upn-or-object-id>."
else
    for reviewer in $reviewers; do
        reviewer_id=$(az ad user show --id "$reviewer" --query id -o tsv) \
            || fail "Reviewer '$reviewer' was not found in the tenant."
        reviewer_ids="$reviewer_ids $reviewer_id"
    done
fi
for reviewer_id in $reviewer_ids; do
    require_guid "Reviewer object ID" "$reviewer_id"
done

app_count=$(az ad app list --filter "displayName eq '$display_name'" --query "length(@)" -o tsv)
case $app_count in
    0)
        printf 'Creating app registration %s...\n' "$display_name"
        # shellcheck disable=SC2046 # Intentionally splits the two TSV fields.
        set -- $(az rest --method post --uri "$GRAPH/applications" \
            --body "{\"displayName\":\"$display_name\",\"signInAudience\":\"AzureADMyOrg\",\"api\":{\"requestedAccessTokenVersion\":2}}" \
            --query "[id, appId]" -o tsv) ;;
    1)
        printf 'Updating existing app registration %s...\n' "$display_name"
        # shellcheck disable=SC2046 # Intentionally splits the two TSV fields.
        set -- $(az ad app list --filter "displayName eq '$display_name'" --query "[0].[id, appId]" -o tsv) ;;
    *) fail "Multiple app registrations are named '$display_name'. Use a unique --display-name." ;;
esac
[ "$#" -eq 2 ] || fail "Could not read the app registration identifiers."
object_id=$1
app_id=$2
require_guid "Application object ID" "$object_id"
require_guid "Application client ID" "$app_id"

app_uri="$GRAPH/applications/$object_id"
audience=$(retry az rest --method get --uri "$app_uri" --query signInAudience -o tsv)
[ "$audience" = AzureADMyOrg ] || fail "App registration '$display_name' is not single-tenant (AzureADMyOrg)."

# Keep existing scope/role IDs stable so issued tokens and assignments stay valid.
scope_id=$(retry az rest --method get --uri "$app_uri" \
    --query "api.oauth2PermissionScopes[?value=='$SCOPE_VALUE'].id | [0]" -o tsv)
role_id=$(retry az rest --method get --uri "$app_uri" \
    --query "appRoles[?value=='$ROLE_VALUE'].id | [0]" -o tsv)
[ -n "$role_id" ] || role_id=$(new_guid)
require_guid "App role ID" "$role_id"
preauthorized=
if [ -z "$scope_id" ]; then
    scope_id=$(new_guid)
    # A new scope must exist before a client can be preauthorized for it.
    preauthorized='[]'
fi
require_guid "Scope ID" "$scope_id"

if [ -n "$preauthorized" ]; then
    retry az rest --method patch --uri "$app_uri" --body "$(application_patch "$preauthorized")" -o none
fi
retry az rest --method patch --uri "$app_uri" \
    --body "$(application_patch "[{\"appId\":\"$caller_app_id\",\"delegatedPermissionIds\":[\"$scope_id\"]}]")" -o none

sp_id=$(retry az ad sp list --filter "appId eq '$app_id'" --query "[0].id" -o tsv)
if [ -z "$sp_id" ]; then
    printf 'Creating enterprise application (service principal)...\n'
    sp_id=$(retry az rest --method post --uri "$GRAPH/servicePrincipals" \
        --body "{\"appId\":\"$app_id\",\"appRoleAssignmentRequired\":true}" --query id -o tsv)
else
    retry az rest --method patch --uri "$GRAPH/servicePrincipals/$sp_id" \
        --body '{"appRoleAssignmentRequired":true}' -o none
fi
require_guid "Service principal object ID" "$sp_id"

for reviewer_id in $reviewer_ids; do
    assigned=$(retry az rest --method get \
        --uri "$GRAPH/users/$reviewer_id/appRoleAssignments?\$filter=resourceId%20eq%20$sp_id" \
        --query "length(value[?appRoleId=='$role_id'])" -o tsv)
    if [ "$assigned" = 0 ]; then
        printf 'Assigning %s to reviewer %s...\n' "$ROLE_VALUE" "$reviewer_id"
        retry az rest --method post --uri "$GRAPH/servicePrincipals/$sp_id/appRoleAssignedTo" \
            --body "{\"principalId\":\"$reviewer_id\",\"resourceId\":\"$sp_id\",\"appRoleId\":\"$role_id\"}" -o none
    fi
done

if [ -n "$azd_env" ]; then
    if [ -z "$azd_tenant" ]; then
        run_azd env set AZURE_TENANT_ID "$tenant_id"
    fi
    run_azd env set EMAIL_INTAKE_API_CLIENT_ID "$app_id"
    run_azd env set EMAIL_INTAKE_REVIEW_CLIENT_ID "$caller_app_id"
fi

cat <<EOF

Entra API registration is ready. No client secret or mailbox permission was created.
  Display name:          $display_name
  Tenant ID:             $tenant_id
  API client ID:         $app_id
  Scope:                 api://$app_id/$SCOPE_VALUE
  Preauthorized caller:  $caller_app_id
  App role:              $ROLE_VALUE (assignment required)
EOF
if [ -n "$azd_env" ]; then
    printf '\nUpdated azd environment %s with EMAIL_INTAKE_API_CLIENT_ID and EMAIL_INTAKE_REVIEW_CLIENT_ID.\n' "$azd_env"
else
    cat <<EOF

Store the identifiers in your azd environment:
  azd env set EMAIL_INTAKE_API_CLIENT_ID "$app_id"
  azd env set EMAIL_INTAKE_REVIEW_CLIENT_ID "$caller_app_id"
EOF
fi
cat <<EOF

After deployment, a reviewer gets an API token with (never paste it into chat or logs):
  az account get-access-token --tenant $tenant_id --scope api://$app_id/$SCOPE_VALUE --query accessToken -o tsv
EOF
