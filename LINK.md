# Eshu Link

Link lets another device use an Eshu without typing a password. Eshu Portal uses it, and Eshu Pocket is meant to use it too. This page is for anyone building such an app.

All paths start with the address shown in **Settings → Link**, such as `http://100.x.y.z:8081`. The connection is private because it goes through Tailscale.

## Linking

1. `GET /api/link/hello` answers `{"app": "eshu", "link": 1}`. Eshu before 7.0.0 answers 404. `link` is the protocol number. It is raised only when older apps can no longer connect.
2. The person presses **Create link code** in Eshu. A code has 8 letters and digits, works once and lasts 10 minutes. The QR code holds `<address>/#link=<code>`.
3. `POST /api/link/pair` with `{"code": "ABCD-EFGH", "name": "Kitchen laptop", "kind": "pocket"}`. `kind` is `portal`, `pocket` or `browser`. The answer holds `token`, `device_id`, `name`, `username`, `host`, `version` and `link`.

Keep `token` in the system's secure storage (Credential Manager, Keychain or Keystore). It is this device's key. Eshu stores only its hash and can't show it again. A `browser` gets a sign-in cookie and no token.

## Using Eshu

Send the key as `Authorization: Bearer <token>` to these addresses only:

| Request | What it does |
|---|---|
| `POST /api/link/session` with `{}` | Signs in. The answer sets the `eshu_session` cookie, which the rest of Eshu's API uses. |
| `POST /api/link/session` with `{"window": true}` | Gives a `ticket` for a web view. Open `<address>/#enter=<ticket>` within 60 seconds. It works once. |
| `GET /api/link/alerts?boot=&after=0` | Pop-ups to show on this device. Send back the `boot` and `after` you got last. It answers when there is something in `alerts`, or after about 20 seconds with none, so allow 40 seconds and then ask again. The first request, with an empty `boot`, answers at once. `version` is the version of Eshu running there. Alerts older than 15 minutes are dropped. |
| `DELETE /api/link/self` | Unlinks this device. |

A device has one sign-in at a time, so a new one ends the last. A sign-in lasts 30 days, and the app can ask for another whenever it gets a 401.

## Answers to expect

| Status | Meaning |
|---|---|
| 401 from `/api/link/…` | The device was unlinked. Delete the key and link again. |
| 403 | The code or ticket is wrong, used or expired. |
| 429 | Too many wrong codes. Wait 5 minutes. |

A device has the same access as the account that linked it. It is unlinked when the person unlinks it, signs out all other devices, changes their password from somewhere else or restores a backup, or when an admin signs the account out, changes its password or deletes it.
