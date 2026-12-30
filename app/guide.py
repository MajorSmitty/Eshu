"""Eshu's built-in manual. Settings → Help shows it, and chat reads it when asked about Eshu."""
import re

from fastapi import APIRouter, Depends

from app import reference
from app.auth import require_user
from app.db import get_conn

router = APIRouter(prefix="/api/help", tags=["help"])

# (title, words in a question that point here, text in Markdown)
TOPICS = [
    ("Getting started", r"\b(start|set ?up|install|begin|new user|first)\w*",
     "Eshu runs AI models on this computer through [Ollama](https://ollama.com/download).\n\n"
     "1. Install Ollama and open it.\n2. Download a model in **Settings → Local Models**. Eshu marks the ones that fit this computer.\n"
     "3. Start a new chat and type a message.\n\nClosing the window leaves Eshu in the system tray so reminders and remote access keep working. "
     "To quit, right-click the tray icon. **Settings → General** can start Eshu with Windows."),
    ("Chat, projects and tools", r"\b(chat|message|reply|project|folder|tool|incognito|attach|file|zip|effort)\w*",
     "- **New Chat** starts a conversation. **Projects** are folders for related chats, with their own instructions.\n"
     "- **Incognito** chats aren't saved, and memory, notes, past chats and tools are off.\n"
     "- Attach documents, pictures or a zip of code to a message.\n"
     "- Turn on **Tools** under the message box to let the model do math, run Python, look up your notes, calendar and documents, "
     "and suggest changes. Nothing is created or changed until you approve it. Smaller models use tools less reliably.\n"
     "- The effort menu sets how long the model thinks before answering."),
    ("Choosing models", r"\b(model|ollama|download|slow|fast|memory|ram|gpu|auto)\w*",
     "Pick a model in the sidebar, or leave it on **Auto** to have one chosen for each message. **Settings → Local Models** downloads and removes models. "
     "Bigger models answer better but need more memory and are slower. If replies are slow, pick a smaller model.\n\n"
     "**No models found:** open Ollama, then download a model in Local Models."),
    ("Research, journal and writing", r"\b(research|search the web|journal|humani[sz]e|rewrite)\w*",
     "- **Research** searches the web (and news for recent topics), reads pages and PDFs, and lists its sources. It needs the internet. "
     "With **Think** or **Think hard** selected it also searches a second time for anything still missing, which is slower.\n"
     "- **Journal** is a private space to talk about your day. Entries stay out of other chats and memory.\n"
     "- **Humanizer** rewrites stiff text so it reads naturally."),
    ("Code Copilot and Repository Analysis", r"\b(code|coding|copilot|repo|repository|program|debug|sandbox)\w*",
     "- **Code Copilot** writes, explains and fixes code. It can return files to download. Admins can point it at a project folder and review changes before applying them.\n"
     "- **Repository Analysis** indexes a codebase so you can search it and ask questions that cite exact lines.\n"
     "- An offline coding reference and a locked-down Python sandbox are built in."),
    ("Notes, calendar and automations", r"\b(note|calendar|event|reminder|appointment|automation|schedule|task|to ?do|ics)\w*",
     "- **Notes** save as you type.\n- **Calendar** has repeating events, reminders and `.ics` import and export. You can also ask in chat to add an event.\n"
     "- **Automations** run steps on a schedule or when something happens, such as research, a summary or a Discord message.\n\n"
     "Reminders and automations only run while Eshu is running."),
    ("Brain, memory and import", r"\b(brain|memory|memories|remember|knowledge|document|book|import|wikipedia|skill|prompt)\w*",
     "- **Settings → Memory** holds facts you want Eshu to remember.\n"
     "- **Settings → Brain** takes your own documents and e-books for Eshu to draw on. An admin can also download an offline encyclopedia there (Simple English Wikipedia) for general knowledge.\n"
     "- **Settings → Import** brings in ChatGPT, Claude or Gemini history.\n- **Skills** and **Prompts** save instructions you use often."),
    ("Voice", r"\b(voice|speak|speech|dictat|microphone|mic\b|read aloud|tts|audio)\w*",
     "Use the microphone to dictate and the speaker button to hear replies. Choose the voice in **Settings → Text-to-Speech**. "
     "The first use downloads voice models, so connect to the internet for it. From a phone, dictation needs the secure `https://` address."),
    ("Phone and other devices (Remote Access)", r"\b(phone|iphone|android|mobile|tablet|remote|tailscale|secure address|https|dns|server.*found)\b",
     "1. Install Tailscale on this computer and the other device and sign in with the same account.\n"
     "2. In **Settings → Remote Access**, turn it on. The secure address is optional and needs **HTTPS Certificates** turned on in Tailscale.\n"
     "3. Open the address shown, or scan the code.\n\nThis computer has to be on, awake and running Eshu.\n\n"
     "**The phone says the server can't be found, but the `http://100.…` address works:** open "
     "[Tailscale DNS settings](https://console.tailscale.com/admin/dns), add **Cloudflare Public DNS** under **Global nameservers**, "
     "turn on **Override DNS servers**, then switch Tailscale off and on on the phone."),
    ("Link and Eshu Portal", r"\b(link|linked|unlink|portal|pair|second (pc|computer)|another (pc|computer)|other (pc|computer)|laptop|queue|waiting|in line|overload)\b",
     "**Link** signs another device in to this Eshu without a password. **Eshu Portal** is Eshu on a second Windows PC, used as a window onto this one. "
     "Models, chats and files stay on the main computer, which has to be on, awake and running Eshu.\n\n"
     "1. On the main computer, turn on **Settings → Remote Access**.\n2. Open **Settings → Link** and press **Create link code**. A code works once and lasts 10 minutes.\n"
     "3. **Second PC:** install Tailscale (same account) and Eshu, choose **Portal PC** when it first opens and enter the address and code. "
     "If Eshu is already set up there, use **Settings → Link → Use this computer as a Portal instead**; its own data is kept but paused.\n"
     "4. **Phone or browser:** scan the code.\n\n"
     "**Settings → Link** also lists linked devices and unlinks them. Changing your password unlinks every other device. "
     "To stop using a PC as a Portal, press **Disconnect this computer** on the same page there.\n\n"
     "**Notifications:** Windows pop-ups from the main computer also appear on your Portals while Eshu is running there, even in the tray. "
     "Pick the events in **Settings → Notifications**. Switch them off for one Portal in **Settings → General** on that computer.\n\n"
     "**Several people at once:** replies that would overload the main computer wait in line and show their place. "
     "People take turns, and automations wait for chats.\n\n"
     "**This computer isn't linked:** it was unlinked on the main computer. Press **Link again** and enter a new code.\n\n"
     "**The Portal can't reach Eshu:** check that Tailscale is on for both computers and that Eshu is running on the main one."),
    ("Discord bot and morning briefing", r"\b(discord|bot|briefing|morning)\w*",
     "1. Create an application at https://discord.com/developers/applications, open **Bot**, choose **Reset Token** and copy it. Keep it private.\n"
     "2. In Discord turn on **Developer Mode**, right-click your name and choose **Copy User ID**.\n"
     "3. Paste both into **Settings → Discord** and save, then add the bot to your server and send `/help`.\n\n"
     "The morning briefing's time, sections and weather city are set on the same page. What you share passes through Discord's servers. "
     "**Summarize the news** there (off by default) adds a few AI sentences per topic. Each is checked against the articles and left out if it can't be confirmed; "
     "this can't tell whether the articles themselves are right."),
    ("Notifications", r"\b(notif|alert|bell|pop ?up)\w*",
     "**Settings → Notifications** chooses where each kind of event goes: the bell, a Windows pop-up or a Discord message."),
    ("Converting files", r"\b(convert|pdf|heic|mp3|mp4|docx)\w*",
     "**Convert** changes documents, pictures, audio, video and PDFs, and can combine files into one PDF. Some Office formats need LibreOffice."),
    ("Accounts and passwords", r"\b(password|account|user|admin|log ?in|sign ?in|recovery|forgot|locked)\w*",
     "The first account is the admin, who adds others in **Settings → Users**. Change your password in **Settings → General**.\n\n"
     "**Forgot the admin password:** on the desktop sign-in screen choose **Forgot password?** and enter your recovery code. "
     "Make a code in **Settings → General**. Other users can ask the admin for a new password."),
    ("Updates", r"\b(update|upgrade|version|release)\w*",
     "**Settings → About** shows the version, checks for updates and installs them. Eshu checks once a day and tells the admin; "
     "you can switch that off there, and choose where the notice goes in **Settings → Notifications**.\n\n"
     "**Portals** follow the main computer. After it is updated, each Portal shows a pop-up; press **Update this Portal** in **Settings → Link** there."),
    ("Data, backups and uninstalling", r"\b(data|backup|restore|uninstall|delete|wipe|reset|privacy|private|stored|offline)\w*",
     "Data is kept in `%APPDATA%\\Eshu`, apart from the program. **Settings → Backups** sets automatic backups and their folder.\n\n"
     "**Settings → General → Danger zone** wipes your chats, resets Eshu or uninstalls it. Uninstalling keeps your data unless you tick the delete box.\n\n"
     "Chatting with a downloaded model works offline. Research, downloads, Discord, weather, news, remote access and updates need the internet."),
    ("When something goes wrong", r"\b(error|wrong|broken|not working|doesn'?t|won'?t|can'?t|fail|crash|stuck|problem|troubleshoot|fix)\w*",
     "- Quit Eshu from the tray and open it again.\n- Check that Ollama is open and a model is downloaded.\n"
     "- **Settings → System Center** (admin) shows what's working and the log. The log is `%APPDATA%\\Eshu\\eshu.log`.\n"
     "- Ask for help in the creator's Discord, linked in **Settings → About**.\n"
     "- Send suggestions with **Give feedback** in **Settings → About**."),
]

# Words that mean the question is about this app, when "Eshu" isn't said
APP_WORDS = (r"\b(brain|copilot|repository analysis|humani[sz]er|incognito|local models|remote access|system center|"
             r"danger zone|morning briefing|recovery code|tools button|secure address|link code|linked devices?)\b")
QUESTION = r"\b(how (do|can|to)|where (is|do|are|can)|why (is|does|doesn'?t|won'?t|can'?t)|can (you|i)|what (is|does|are))\b"
FEATURES = r"\b(settings|setting|sidebar|model|ollama|discord|tailscale|calendar|note|automation|backup|password|update)s?\b"


def about_eshu(question: str) -> bool:
    text = question.lower()
    if not re.search(r"\beshu\b|" + APP_WORDS, text) and reference.languages_in(question):
        return False  # "how do I update a row in SQL" is about code, not about this app
    return bool(re.search(r"\beshu\b|" + APP_WORDS, text)
                or (re.search(QUESTION, text) and re.search(FEATURES, text) and len(text) < 300))


def pick(question: str, limit: int = 3) -> list[tuple[str, str]]:
    scored = []
    for index, (title, words, text) in enumerate(TOPICS):
        hits = len(re.findall(words, question.lower()))
        if hits:
            scored.append((-hits, index, title, text))
    chosen = [(t, x) for _, _, t, x in sorted(scored)[:limit]]
    return chosen or [(TOPICS[0][0], TOPICS[0][2])]


def status(uid: int, question: str) -> str:
    """What is true on this computer right now. Holds no passwords, tokens or addresses."""
    from app import catalog
    from app.about import VERSION
    lines = [f"Eshu version: {VERSION}"]
    try:
        names = [m["name"] for m in catalog.installed()]
        lines.append("Ollama: running. Installed models: " + (", ".join(names[:20]) or "none"))
    except Exception:
        lines.append("Ollama: not reachable")
    with get_conn() as c:
        row = c.execute("SELECT role FROM users WHERE id=?", (uid,)).fetchone()
    admin = bool(row) and row["role"] == "admin"
    lines.append(f"The person asking is {'an admin' if admin else 'a regular user (not an admin)'}.")
    if admin and re.search(r"phone|remote|tailscale|secure address|mobile|https", question.lower()):
        try:
            from app.phone_access import status_data
            s = status_data()
            lines.append(f"Tailscale installed: {s['installed']}, signed in: {s['signed_in']}, remote access on: {s['enabled']}, "
                         f"secure address on: {s['secure']['enabled']}")
        except Exception:
            pass
    return "\n".join(lines)


def context_for(uid: int, question: str) -> str:
    """Text to add to the system prompt, or nothing when the question isn't about Eshu."""
    if not about_eshu(question):
        return ""
    manual = "\n\n".join(f"## {title}\n{text}" for title, text in pick(question))
    return ("\n\nThe user may be asking about Eshu, the app you are running in. Answer from this manual and status. "
            "If they don't cover it, say you aren't sure; don't invent buttons or settings.\n\n"
            f"{manual}\n\n## Right now\n{status(uid, question)}")


@router.get("")
def topics(uid: int = Depends(require_user)):
    return [{"title": title, "text": text} for title, _, text in TOPICS]
