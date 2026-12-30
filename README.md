# Eshu

**Your own AI workspace, running on your own computer.**

Eshu is a Windows desktop app for chatting, writing, researching, coding and organizing your day with AI models that run on your PC through [Ollama](https://ollama.com). There is no subscription, and your chats, notes and files are stored on your computer.

Created by **Major Smitty** (Kevin L. Smith). [Join the Discord](https://discord.com/invite/FGsf2wtXQ4)

---

## What you can do with it

### Talk and write
- **Chat** for everyday questions, with replies that appear as they are written.
- **Research** searches the web and news, reads pages and PDFs, and answers with its sources. Choose **Think** for a second round of searching.
- **Journal** is a space to talk about your day. Entries stay out of your other chats and memory. It is not a therapist.
- **Humanizer** rewrites stiff text so it reads more naturally.
- **Incognito chat** for conversations you don't want saved.
- **Voice**: dictate messages and have replies read aloud.

### Code
- **Code Copilot** helps write, explain and fix code. Admins can point it at a project folder and review proposed changes before applying them.
- **Repository Analysis** lets you browse a codebase, search it, find where things are used and ask questions that point to exact lines.
- A built-in **offline coding reference** (JavaScript, TypeScript, HTML, CSS, Python, SQL, PowerShell, C#, Go and Rust) and a locked-down **Python sandbox** for testing.

### Stay organized
- **Projects** group related chats into folders.
- **Notes** save as you type, with search, pinning and formatting.
- **Calendar** has repeating events, reminders and `.ics` import and export. You can also ask in chat, such as "Set up lunch with Sam at noon on the 12th", and approve the change.
- **Automations** run tasks on a schedule or when something happens.
- **Search everything** finds things across your workspace.

### Teach it about you
- **Memory** keeps the facts you want Eshu to remember.
- **Brain** lets you add your own documents and books for it to draw on.
- **Import** brings in your history from ChatGPT, Claude or Gemini exports.
- **Skills** and **Prompts** save instructions you use often.
- **General knowledge** (optional download) is an offline copy of Simple English Wikipedia the model can draw on.

### Ask Eshu about Eshu
- The assistant knows Eshu's features and can help troubleshoot them. There is also a **Help** page in Settings.
- With **Tools** turned on in chat, it can look up your notes, calendar, projects and automations, and suggest changes that you approve.

### Handy tools
- **Convert** changes documents, pictures (including iPhone HEIC photos), audio, video and PDFs. It can also combine files into one PDF. Some Office formats need [LibreOffice](https://www.libreoffice.org).
- **Auto model selection** picks a suitable installed model for each message, or you choose one yourself.

### Use it from elsewhere
- **Eshu Portal**: install Eshu on a second PC and use the one on your main computer. The models and your data stay on the main one, your notifications pop up on both, and the Portal can update itself to match.
- **Link** signs in another PC, phone or browser with a one-time code instead of your password. You can unlink any device.
- **Several people at once**: when replies would overload the main computer, they wait in line, show their place, and people take turns.
- **Phone and other devices** through [Tailscale](https://tailscale.com), a private connection to your PC, with an optional secure `https://` address.
- **Discord bot** for chatting, web research, reminders and your calendar, using your own bot.
- **Morning briefing** in Discord with weather, events, tasks and headlines, written and spoken. An optional AI news summary is fact-checked against the articles before it's sent.

### Share it safely
- Separate accounts for each person, with admin controls.
- Automatic backups to a folder you choose.
- An activity log.

---

## Getting started

**You need:** a Windows 10 or 11 PC and [Ollama](https://ollama.com/download). Bigger models need more memory and benefit from a graphics card.

1. **Install Ollama** and open it.
2. **Download `Eshu-Setup.exe`** from [Releases](../../releases/latest).
3. **Run it.** If Windows says it protected your PC, click **More info**, then **Run anyway**. Do this only for a copy downloaded from this page.
4. **Start Eshu** from the Start menu.
5. **Choose Main PC and create your account.** The first account is the admin.
6. **Choose your first model** when Eshu offers it. It suggests ones that fit your computer, and you can add more later.

Have a suggestion? [Send feedback](https://forms.gle/qJqc83KR9XG9rEA89), or use **Give feedback** in **Settings → About**.

### Use your Eshu on a second PC
1. Install [Tailscale](https://tailscale.com/download) on both computers and sign in with the same account.
2. On the main computer, turn on **Settings → Remote Access**, then press **Create link code** in **Settings → Link**.
3. Install Eshu on the second computer. When it first opens, choose **Portal PC** and enter the address and code. Ollama isn't needed there.

Eshu tells you when a new version is out. To update, open **Settings → About** and click **Check for updates**.

## What needs the internet

Chatting with a downloaded model works offline. You need a connection for:
- Research and other web lookups
- Downloading models, including the voice and dictation models the first time you use them
- Discord, weather, news headlines, access from other devices and updates

## Good to know
- AI models can be wrong. Check anything important.
- Reminders and automations only run while Eshu is running. You can set it to start with Windows.
- To reach Eshu from your phone or a Portal, your main PC has to be on and awake.
- Your data is kept in `%APPDATA%\Eshu`, separate from the program, so updates don't remove it.

## Building from source
You need Windows, Python 3.12 and Node 22. In PowerShell, from this folder:

```powershell
powershell -ExecutionPolicy Bypass -File .\build.ps1
```

The app is created in `dist\Eshu`. To make the installer, install [Inno Setup](https://jrsoftware.org/inno-setup/downloads) and run `installer.ps1`. To make the files for a release, raise `VERSION` in `app\about.py`, then run `release.ps1`.

| Folder or file | What it is |
|---|---|
| `app/` | The Python server |
| `web/` | The React interface |
| `desktop.py`, `tray.py` | The Windows window and tray icon |
| `portal.py` | Eshu Portal, the window onto another computer's Eshu |
| `LINK.md` | How other apps can link to Eshu |
| `build_reference.py` | Builds the offline coding reference |

## Third-party software
Weather data is from [Open-Meteo](https://open-meteo.com) (CC BY 4.0, free for non-commercial use). Speech uses [Kokoro](https://github.com/hexgrad/kokoro) (Apache 2.0).

Eshu includes [FFmpeg](https://ffmpeg.org) (GPL, [source](https://ffmpeg.org/download.html)) and libheif/x265 through [pillow-heif](https://github.com/bigcat88/pillow_heif) (LGPL/GPL).
