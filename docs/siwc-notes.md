# Sign in with ChatGPT: notes for gg-skills

Read on 2026-12-02 from OpenAI's docs at https://developers.openai.com/siwc (the pages "Registration and sign-in",
"Token reference", "Accounts and sessions", "Errors and recovery", "Models and inference", "Preview limitations",
"UI/UX guidelines"). Markdown versions of every page are at the same URL plus `.md`.

## What it gives us

A visitor signs in with their ChatGPT account and grants our app permission to run "eligible Responses API
requests" on their ChatGPT plan. In gg-skills that means a Codex battle can bill the visitor's plan instead of
Corridor's OpenAI key. It doesn't grant access to their conversations.

## Status for a hosted site: pending OpenAI partner docs

The public docs describe the **open-source / locally hosted** flow: dynamic client registration
(`client_id=dynamic_agent_client`), no client secret, and a redirect URI that must be an HTTP loopback address on
`127.0.0.1`. A hosted website can't use that flow. OpenAI offers paid or remotely hosted apps a partner flow after
approval through the interest form; its client ID, redirect rules and any client secret are not public yet.

So everything below that is specific to the hosted flow comes from **settings**, not constants, and the feature
stays off (`GGSKILLS_SIWC_ENABLED=false`) until OpenAI approves Corridor and issues the values.

## OAuth (authorization code + PKCE + OIDC)

| Item | Value from the docs | Setting |
|---|---|---|
| Authorize URL | `https://auth.openai.com/api/accounts/authorize` | `siwc_authorize_url` |
| Token URL | `https://auth.openai.com/api/accounts/oauth/token` | `siwc_token_url` |
| Scopes | identity `openid profile email`; plan usage `offline_access resource.invoke chatgpt.tokens.use.direct` | `siwc_scopes` |
| JWKS | `https://auth.openai.com/.well-known/jwks.json` for the public issuer. Confirm the hosted endpoint with OpenAI. | `siwc_jwks_url` |
| Resource | `https://api.openai.com/v1` (sent on authorize, code exchange and refresh) | `siwc_resource` |
| Client ID | issued per integration (partner flow: issued by OpenAI) | `siwc_client_id` |
| Client secret | omitted for a public client. A provisioned confidential client uses HTTP Basic at the token endpoint. | `siwc_client_secret` (optional) |
| Redirect URI | ours: `{public_url}/auth/chatgpt/callback` (partner flow) | derived from `public_url` |

Authorize request parameters: `client_id`, `response_type=code`, `redirect_uri`, `scope`, `resource`, `state`
(fresh random, validated on return), `nonce` (fresh random, checked in the ID token), `code_challenge_method=S256`,
`code_challenge` (base64url SHA-256 of the verifier, no padding). Optional on later sign-ins: `id_token_hint`,
`login_hint`.

Callback: `error=access_denied` → stop, exchange nothing. Otherwise validate `state`, then POST a form-encoded
`grant_type=authorization_code` with `client_id`, `code`, `code_verifier`, the same `redirect_uri` and the same
`resource`. When a confidential client secret is configured, the client authenticates with HTTP Basic. `invalid_grant` → discard the code and start over.

The self-hosted flow uses a stable `ext_agent_host_id` for each runtime host. It is separate from the
client ID, account subject, and workspace. Whether and how the hosted app must supply it is pending OpenAI
partner docs.

Token response: `access_token`, `refresh_token` (with `offline_access`), `id_token`, `token_type`, `expires_in`,
`scope` (space-separated granted scopes), `earliest_refresh_at`.

Checks before saving a connection:
- The ID token's `iss` is `https://auth.openai.com`, `aud` is our client ID, it isn't expired, and its `nonce`
  matches the one saved for this attempt. Its `sub` is the account identity.
- gg-skills verifies the ID token’s RS256 signature against the configured JWKS over HTTPS. An enabled deployment
  requires a client ID, trusted JWKS URL, and valid Fernet key.
- The granted scopes include `chatgpt.tokens.use.direct`. Without it, plan usage is not enabled: don't connect.

## Tokens

- Access tokens last one hour (`expires_in: 3600`).
- Refresh tokens last 30 days and **rotate**: each refresh returns a replacement. Store the latest; **serialise
  refreshes** for the same account so two processes never race a rotating token (gg-skills locks the visitor's
  connection row while refreshing).
- Refresh: POST form-encoded `grant_type=refresh_token`, `client_id`, `refresh_token`, `resource`; omit `scope`.
- Don't refresh before `earliest_refresh_at` unless the access token has actually expired.
- Refresh errors meaning "sign in again": `invalid_grant`, `invalid_refresh_token`, `token_expired`,
  `refresh_token_expired`, `refresh_token_invalidated`, `refresh_token_reused`. Clear the tokens. `invalid_client`
  is our configuration.
- Never log tokens. gg-skills stores them encrypted (Fernet, `GGSKILLS_TOKEN_ENCRYPTION_KEY`).
- OpenAI doesn't notify apps when a user disconnects in ChatGPT settings; a failed refresh or request tells us.

## Inference

`POST https://api.openai.com/v1/responses` with `Authorization: Bearer <access token>`. Requests must set
`store: false` and `stream: true` (the gateway forces both). Unsupported: image generation, file search, Code
Interpreter, native computer use, hosted MCP/connectors, audio/video input, the Files API, transcription. The Codex
CLI's shell and patch tools are client-side function tools, which are supported.

## Errors that matter to a battle

- **Plan usage limit:** HTTP 429 with `error.code = "subscription_sharing_usage_limit_exceeded"`, or a streamed
  `response.failed` event whose `response.error.code` is that value. The gateway marks the side's token
  `plan_limited`; the battle is void with reason `plan_limit` (never a loss for either side).
- `subscription_sharing_user_not_eligible` (403), `subscription_sharing_invalid_user` (401),
  `chatpass_v2_*` (403): the visitor's plan can't be used; a failed request voids the battle as infrastructure.
- Direct-admission failures before a stream may be `{"detail": "..."}` rather than an `error` object.

## UI wording (OpenAI's guidelines, which gg-skills follows over the plan's wording)

- The sign-in action is labelled **Continue with ChatGPT** (black button with the ChatGPT logo).
- When a request uses the visitor's plan, show **Using ChatGPT plan** near the composer with a **Manage usage**
  link to https://chatgpt.com/settings/usage.
- On a usage-limit error, show **Usage limit reached** with **Manage usage** as the primary action.
- After the first sign-in, a one-time confirmation: **You're using your ChatGPT plan** with **Got it**.

References: [Registration and sign-in](https://developers.openai.com/siwc/token-sharing-open-source/sign-in), [Website integration](https://developers.openai.com/siwc/website), [Token reference](https://developers.openai.com/siwc/token-sharing-open-source/token-reference), [Errors and recovery](https://developers.openai.com/siwc/token-sharing-open-source/errors-and-recovery), [UI/UX guidelines](https://developers.openai.com/siwc/ui-ux-guidelines).
