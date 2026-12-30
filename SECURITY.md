# Security and private data

- Your data is stored in `%APPDATA%\Eshu`. Anyone who can use your Windows account can read those files.
- The Discord token and the desktop sign-in are kept in Windows Credential Manager when it is available.
- Eshu listens only on this computer. Other devices reach it through Tailscale. Don't expose it to the public internet.
- Use a strong password for every account, and sign out devices you no longer use in Settings → Remote Access.
- A link code signs a device in to the account that made it. It works once and ends after 10 minutes. Don't share it.
- Eshu keeps only a hash of each linked device's key. A Portal keeps its key in Windows Credential Manager.
- If a linked device is lost, unlink it in Settings → Link. Changing your password unlinks every other device.
- Don't upload `.env`, databases, backups, exports or tokens to GitHub.
- Report security problems privately to the maintainer rather than in a public issue.
