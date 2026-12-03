#!/bin/sh
# Create a customer organization (and optionally a local test user) in Keycloak. Uses only shell built-ins because
# the Keycloak image has no awk/sed/head. Run inside the keycloak container:
#   docker compose -f docker-compose.prod.yml --env-file deploy/.env exec -T keycloak sh < deploy/keycloak/bootstrap-org.sh
# Variables: ORG_ALIAS (acme), ORG_NAME (Acme), ORG_DOMAIN (acme.example), TEST_USER_EMAIL / TEST_USER_PASSWORD
# (optional, staging only). Production customers normally link their own IdP to the organization instead.
set -eu
KC=/opt/keycloak/bin/kcadm.sh
ORG_ALIAS=${ORG_ALIAS:-acme}
ORG_NAME=${ORG_NAME:-Acme}
ORG_DOMAIN=${ORG_DOMAIN:-acme.example}
first() { set -- $1; echo "${1:-}"; }

$KC config credentials --server http://localhost:8080 --realm master \
  --user "$KC_BOOTSTRAP_ADMIN_USERNAME" --password "$KC_BOOTSTRAP_ADMIN_PASSWORD" >/dev/null
org_id() {
  for line in $($KC get organizations -r extensyv --fields id,alias --format csv --noquotes); do
    if [ "${line#*,}" = "$ORG_ALIAS" ]; then echo "${line%%,*}"; return; fi
  done
}
ORG_ID=$(org_id)
if [ -z "$ORG_ID" ]; then
  $KC create organizations -r extensyv -s name="$ORG_NAME" -s alias="$ORG_ALIAS" -s enabled=true \
    -s "domains=[{\"name\":\"$ORG_DOMAIN\",\"verified\":false}]" >/dev/null
  ORG_ID=$(org_id)
fi
echo "organization $ORG_ALIAS = $ORG_ID"
if [ -n "${TEST_USER_EMAIL:-}" ]; then
  $KC create users -r extensyv -s username="$TEST_USER_EMAIL" -s email="$TEST_USER_EMAIL" -s emailVerified=true \
    -s enabled=true -s firstName="${TEST_USER_FIRST:-Test}" -s lastName="${TEST_USER_LAST:-User}" >/dev/null 2>&1 || true
  $KC set-password -r extensyv --username "$TEST_USER_EMAIL" --new-password "$TEST_USER_PASSWORD" || \
    echo "password unchanged (already set)"
  USER_ID=$(first "$($KC get users -r extensyv -q email="$TEST_USER_EMAIL" -q exact=true --fields id --format csv --noquotes)")
  $KC create "organizations/$ORG_ID/members" -r extensyv -b "\"$USER_ID\"" >/dev/null 2>&1 || true
  echo "user $TEST_USER_EMAIL ($USER_ID) is a member of $ORG_ALIAS"
fi
