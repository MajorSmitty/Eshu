# Security and private data

- Your data is stored in `%APPDATA%\Eshu`. Anyone who can use your Windows account can read those files.
- The Discord token and the desktop sign-in are kept in Windows Credential Manager when it is available.
- Eshu listens only on this computer. Other devices reach it through Tailscale. Don't expose it to the public internet.
- Use a strong password for every account, and sign out devices you no longer use in Settings → Remote Access.
- Don't upload `.env`, databases, backups, exports or tokens to GitHub.
- Report security problems privately to the maintainer rather than in a public issue.
