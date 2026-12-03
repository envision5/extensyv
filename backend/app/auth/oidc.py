"""OpenID Connect relying party: discovery, authorization code + PKCE, ID token verification.

Works with any compliant provider. The reference deployment is Keycloak with Organizations, which federates each
customer's own IdP (SAML or OIDC) behind one issuer.
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import time
from typing import Any
from urllib.parse import parse_qsl, urlencode

import httpx
import jwt

from ..config import Settings

log = logging.getLogger("extensyv.oidc")
ASYMMETRIC_ALGS = {"RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384", "ES512", "EdDSA"}
CACHE_SECONDS = 3600


class OIDCError(Exception):
    """The provider's answer could not be trusted or used."""


def pkce_challenge(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()


class OIDCProvider:
    def __init__(self, settings: Settings, http: httpx.AsyncClient | None = None):
        self.settings = settings
        self.issuer = settings.oidc_issuer.rstrip("/")
        self._http = http
        self._meta: dict[str, Any] | None = None
        self._meta_at = 0.0
        self._jwks: jwt.PyJWKSet | None = None
        self._jwks_at = 0.0

    @property
    def enabled(self) -> bool:
        return bool(self.settings.oidc_issuer and self.settings.oidc_client_id)

    @property
    def redirect_uri(self) -> str:
        return self.settings.public_url.rstrip("/") + "/auth/callback"

    async def _get(self, url: str) -> httpx.Response:
        if self._http is not None:
            return await self._http.get(url)
        async with httpx.AsyncClient(timeout=self.settings.oidc_timeout) as c:
            return await c.get(url)

    async def _post(self, url: str, data: dict, auth: tuple[str, str] | None) -> httpx.Response:
        headers = {"Accept": "application/json"}
        if self._http is not None:
            return await self._http.post(url, data=data, auth=auth, headers=headers)
        async with httpx.AsyncClient(timeout=self.settings.oidc_timeout) as c:
            return await c.post(url, data=data, auth=auth, headers=headers)

    async def metadata(self) -> dict[str, Any]:
        if self._meta is None or time.monotonic() - self._meta_at > CACHE_SECONDS:
            url = self.settings.oidc_discovery_url or (self.issuer + "/.well-known/openid-configuration")
            if not url.endswith("/.well-known/openid-configuration"):
                url = url.rstrip("/") + "/.well-known/openid-configuration"
            r = await self._get(url)
            if r.status_code != 200:
                raise OIDCError(f"discovery failed: HTTP {r.status_code}")
            meta = r.json()
            if meta.get("issuer", "").rstrip("/") != self.issuer:
                raise OIDCError("discovery document names a different issuer")
            self._meta, self._meta_at = meta, time.monotonic()
        return self._meta

    async def _keys(self, refresh: bool = False) -> jwt.PyJWKSet:
        if refresh or self._jwks is None or time.monotonic() - self._jwks_at > CACHE_SECONDS:
            r = await self._get((await self.metadata())["jwks_uri"])
            if r.status_code != 200:
                raise OIDCError(f"JWKS fetch failed: HTTP {r.status_code}")
            self._jwks, self._jwks_at = jwt.PyJWKSet.from_dict(r.json()), time.monotonic()
        return self._jwks

    async def _key_for(self, kid: str | None) -> Any:
        for attempt in (False, True):  # refetch once: the provider may have rotated keys
            keys = await self._keys(refresh=attempt)
            for k in keys.keys:
                if kid is None or k.key_id == kid:
                    return k.key
        raise OIDCError("ID token signed with an unknown key")

    async def authorization_url(self, *, state: str, nonce: str, verifier: str, login_hint: str | None = None,
                                org_hint: str | None = None) -> str:
        meta = await self.metadata()
        params = {
            "response_type": "code",
            "client_id": self.settings.oidc_client_id,
            "redirect_uri": self.redirect_uri,
            "scope": self.settings.oidc_scopes,
            "state": state,
            "nonce": nonce,
            "code_challenge": pkce_challenge(verifier),
            "code_challenge_method": "S256",
        }
        if login_hint:
            params["login_hint"] = login_hint
        if org_hint:
            params["kc_org"] = org_hint  # Keycloak Organizations; ignored by other providers
        params.update(dict(parse_qsl(self.settings.oidc_extra_auth_params)))
        return meta["authorization_endpoint"] + "?" + urlencode(params)

    async def exchange(self, code: str, verifier: str) -> dict[str, Any]:
        meta = await self.metadata()
        data = {"grant_type": "authorization_code", "code": code, "redirect_uri": self.redirect_uri,
                "code_verifier": verifier}
        auth = None
        if self.settings.oidc_client_secret:
            auth = (self.settings.oidc_client_id, self.settings.oidc_client_secret)
        else:
            data["client_id"] = self.settings.oidc_client_id
        r = await self._post(meta["token_endpoint"], data, auth)
        if r.status_code != 200:
            raise OIDCError(f"token exchange failed: HTTP {r.status_code}")
        tokens = r.json()
        if "id_token" not in tokens:
            raise OIDCError("token response has no id_token")
        return tokens

    async def verify_id_token(self, id_token: str, nonce: str) -> dict[str, Any]:
        try:
            header = jwt.get_unverified_header(id_token)
        except jwt.PyJWTError as e:
            raise OIDCError(f"malformed ID token: {e}") from e
        alg = header.get("alg")
        meta = await self.metadata()
        allowed = ASYMMETRIC_ALGS & set(meta.get("id_token_signing_alg_values_supported", ["RS256"]))
        if alg not in allowed:
            raise OIDCError(f"ID token algorithm {alg!r} is not allowed")
        key = await self._key_for(header.get("kid"))
        try:
            claims = jwt.decode(id_token, key=key, algorithms=[alg], audience=self.settings.oidc_client_id,
                                issuer=meta["issuer"], leeway=60,
                                options={"require": ["exp", "iat", "iss", "aud", "sub"]})
        except jwt.PyJWTError as e:
            raise OIDCError(f"ID token rejected: {e}") from e
        if claims.get("nonce") != nonce:
            raise OIDCError("ID token nonce does not match")
        aud = claims.get("aud")
        if isinstance(aud, list) and len(aud) > 1 and claims.get("azp") != self.settings.oidc_client_id:
            raise OIDCError("ID token azp does not match")
        return claims

    async def userinfo(self, access_token: str) -> dict[str, Any]:
        meta = await self.metadata()
        url = meta.get("userinfo_endpoint")
        if not url or not access_token:
            return {}
        headers = {"Authorization": f"Bearer {access_token}"}
        if self._http is not None:
            r = await self._http.get(url, headers=headers)
        else:
            async with httpx.AsyncClient(timeout=self.settings.oidc_timeout) as c:
                r = await c.get(url, headers=headers)
        return r.json() if r.status_code == 200 else {}

    async def end_session_url(self, id_token_hint: str | None) -> str | None:
        try:
            meta = await self.metadata()
        except (OIDCError, httpx.HTTPError):
            return None
        url = meta.get("end_session_endpoint")
        if not url:
            return None
        params = {"post_logout_redirect_uri": self.settings.public_url.rstrip("/") + "/login",
                  "client_id": self.settings.oidc_client_id}
        if id_token_hint:
            params["id_token_hint"] = id_token_hint
        return url + "?" + urlencode(params)


def org_aliases(claims: dict[str, Any], claim: str) -> list[str]:
    """Keycloak emits the organization claim as a list, a map keyed by alias, or a string, depending on mappers."""
    value = claims.get(claim)
    if value is None:
        return []
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return [value]
    if isinstance(value, dict):
        return [str(k) for k in value]
    if isinstance(value, list):
        return [str(v) for v in value if isinstance(v, (str, int))]
    return []
