"""The built-in tools of each engine, by the names the pinned images use.

Only these ids can be switched from Resonance. Update the lists when an image is
updated. A third entry in a row is the description, a fourth says why the tool
cannot work here, which makes it visible but not switchable.
"""

_OPENCLAW = {
    "Web": [
        ("web_fetch", "Read web pages", "Reads a page's text. No key needed."),
        ("web_search", "Search the web", "Needs a search provider set up in OpenClaw's panel."),
        ("x_search", "Search X", "Searches posts on X. Needs an xAI key."),
        ("browser", "Use a browser", "Opens and clicks through websites.", "This OpenClaw has no browser installed."),
    ],
    "Files": [
        ("ls", "List files", "Lists its workspace folder."),
        ("read", "Read files", "Reads files in its workspace."),
        ("write", "Write files", "Creates or replaces files in its workspace."),
        ("edit", "Edit files", "Changes parts of files in its workspace."),
        ("apply_patch", "Patch files", "Changes several files in its workspace at once."),
    ],
    "Commands and code": [
        ("exec", "Run shell commands", "Runs any command inside OpenClaw's container. That includes changing OpenClaw's own settings and tools."),
        ("process", "Manage running commands", "Checks on and stops commands it started."),
        ("code_execution", "Run code remotely", "Runs analysis on xAI's servers. Needs an xAI key."),
        ("secrets", "Manage saved credentials", "Asks for credentials and stores them in OpenClaw."),
        ("terminal", "Shared terminals", "Types in terminals opened in OpenClaw's panel."),
        ("portal", "Share a local web app", "Shows a web app it started through OpenClaw."),
    ],
    "Memory": [
        ("memory_search", "Search its notes", "Looks through OpenClaw's own memory."),
        ("memory_get", "Read its notes", "Opens OpenClaw's own memory files."),
    ],
    "Media": [
        ("view_image", "Look at images", "Needs a model that can see images."),
        ("pdf", "Read PDFs", "Pulls the text out of PDF files."),
        ("image_generate", "Create images", "Needs an image provider."),
        ("music_generate", "Create music", "Needs a music provider."),
        ("video_generate", "Create videos", "Needs a video provider."),
        ("tts", "Speak text aloud", "Needs a speech provider."),
        ("transcripts", "Meeting transcripts", "Reads and manages recorded meetings."),
    ],
    "Schedules and tasks": [
        ("automations", "Schedule its own jobs", "Runs by itself later. Resonance does not list these jobs."),
        ("create_goal", "Set a goal", "Starts a goal for the conversation."),
        ("get_goal", "Check its goal", "Reads the current goal."),
        ("update_goal", "Update its goal", "Completes, pauses or resumes the goal."),
        ("progress_card", "Progress card", "Keeps a progress summary in OpenClaw's panel."),
        ("ask_user", "Ask you a question", "Waits for an answer in OpenClaw's panel."),
        ("suggest_task", "Suggest a task", "Offers follow-up work in OpenClaw's panel."),
        ("dismiss_task", "Withdraw a suggestion", "Removes a task it suggested."),
        ("decision_evaluate", "Weigh a decision", "Asks its decision model about the evidence."),
    ],
    "Skills": [
        ("skills_search", "Find skills", "Searches the skills installed in OpenClaw."),
        ("skills_read", "Read skills", "Opens a skill's instructions."),
        ("skill_library", "Write skills", "Saves new skills to its library."),
        ("skill_workshop", "Improve skills", "Changes and restores skills it learned."),
    ],
    "Conversations and helpers": [
        ("session_status", "Session status", "Shows its model and usage."),
        ("sessions_list", "List its conversations", "Lists other conversations in this OpenClaw."),
        ("sessions_history", "Read its conversations", "Reads other conversations in this OpenClaw."),
        ("sessions_search", "Search its conversations", "Searches past chats in this OpenClaw."),
        ("sessions", "Organise conversations", "Renames, pins and archives them."),
        ("sessions_create", "Start a conversation", "Opens a separate session that can work by itself."),
        ("sessions_send", "Message another session", "Gives work to another session in this OpenClaw."),
        ("sessions_spawn", "Start helpers", "Starts sub-agents, which use more tokens."),
        ("sessions_yield", "Wait for helpers", "Pauses until its sub-agents finish."),
        ("subagents", "Manage helpers", "Lists and stops its background work."),
        ("agents_list", "List OpenClaw agents", "Lists agents set up inside this OpenClaw."),
        ("session_project", "Move to a project", "Moves the conversation into a project."),
        ("presence", "See who is online", "Lists connected people and devices."),
    ],
    "Messaging": [
        ("message", "Send messages", "Sends through chat apps connected in OpenClaw's panel."),
        ("conversations_list", "List outside chats", "Lists people and groups it can write to."),
        ("conversations_send", "Write to an outside chat", "Sends to a person or group in a chat app."),
        ("conversations_turn", "Write and wait for a reply", "Sends to a chat app and waits for the answer."),
    ],
    "Panel and devices": [
        ("show_widget", "Show widgets", "Draws small interactive views in OpenClaw's panel."),
        ("dashboard", "Arrange the dashboard", "Changes the dashboard in OpenClaw's panel."),
        ("screen", "Drive the panel", "Clicks around in OpenClaw's own panel."),
        ("theme", "Change the theme", "Changes how OpenClaw's panel looks."),
        ("canvas", "Canvas", "Draws on a paired device. Needs the Canvas plugin."),
        ("nodes", "Paired devices", "Uses phones and computers paired with OpenClaw."),
        ("computer", "Control a computer", "Moves the mouse and types on a paired computer."),
        ("mobile_ui", "Control a phone", "Taps and types on a paired Android phone."),
    ],
    "GitHub": [
        ("github_identity_status", "Check GitHub sign-in", "Shows which GitHub account it would use."),
        ("github_publish", "Open a draft pull request", "Publishes its work to GitHub. Needs GitHub set up."),
    ],
    "Change OpenClaw itself": [
        ("gateway", "Update and restart", "Updates or restarts OpenClaw and reads its settings."),
        ("plugins", "Manage plugins", "Installs plugins, which can add tools that are not listed here."),
        ("openclaw", "Set up OpenClaw", "Changes OpenClaw's settings, including its own tools."),
    ],
}
_HERMES = {
    "Web": [
        ("web", "Search and read the web", "Needs a search provider set up in Hermes' panel."),
        ("browser", "Use a browser", "Opens and clicks through websites in its own browser."),
        ("x_search", "Search X", "Searches posts on X. Needs an xAI key."),
    ],
    "Files, commands and code": [
        ("file", "Work with files", "Reads, writes, changes and searches files in Hermes' container."),
        ("terminal", "Run shell commands", "Runs any command inside Hermes' container. That includes changing Hermes' own settings and tools."),
        ("code_execution", "Run code", "Runs Python that it writes, inside Hermes' container."),
    ],
    "Memory and planning": [
        ("memory", "Keep its own notes", "Remembers things between chats, inside Hermes."),
        ("session_search", "Search past chats", "Searches Hermes' own conversation history."),
        ("todo", "Task list", "Plans its steps while it works."),
        ("skills", "Skills", "Uses, writes and changes its skills."),
        ("clarify", "Ask you a question", "Asks for details before it goes on."),
        ("delegation", "Start helpers", "Starts sub-agents, which use more tokens."),
        ("cronjob", "Schedule its own jobs", "Runs by itself later. Resonance does not list these jobs."),
        ("kanban", "Task board", "Uses Hermes' own task board."),
    ],
    "Media": [
        ("vision", "Look at images", "Needs a model that can see images."),
        ("video", "Watch videos", "Needs a model that can see video."),
        ("image_gen", "Create images", "Needs an image provider."),
        ("video_gen", "Create videos", "Needs a video provider."),
        ("tts", "Speak text aloud", "Turns text into an audio file."),
    ],
    "Accounts": [
        ("connections", "Hermes connections", "Links outside accounts to Hermes. These skip Resonance approvals."),
    ],
}
_GENESIS = {
    "Help": [
        ("ask_owner", "Ask you to choose", "Stops and asks you something, with answers to click."),
        ("react", "React with an emoji", "Puts a reaction on a message that stands out. You can react to its messages too."),
        ("handbook", "Look things up in the handbook", "Reads how Resonance works, so it can help you set things up."),
    ],
    "Memory": [
        ("remember", "Save facts", "Adds facts about you and your work to its memory."),
        ("correct_memory", "Correct facts", "Replaces or forgets a fact when you say it is wrong. You can undo it under Memory."),
        ("recall_conversation", "Look back at the chat", "Searches older messages that are only summarised."),
    ],
    "Pictures": [
        ("find_pictures", "Search old pictures", "Finds pictures you sent before by what they show, their name or what was said."),
        ("view_picture", "Look at old pictures again", "Needs a model that can see, on an endpoint that allows files."),
    ],
    "Showing things": [
        ("show_in_chat", "Show pictures and documents", "Puts pictures, camera views and documents in its replies for you to open."),
        ("write_document", "Write documents", "Makes reports, tables, drawings and other files you can download."),
        ("edit_document", "Change documents", "Changes parts of a text document. The version before stays."),
        ("find_documents", "Find documents", "Looks through documents it made and files you gave it."),
        ("read_document", "Read documents", "Reads long files to the end, and files inside an archive or a mail."),
    ],
    "Protocols": [
        ("create_protocol", "Create protocols", "Saves a set of steps, which it may also schedule."),
        ("run_protocol", "Run protocols", "Follows the steps of a saved protocol when you ask."),
        ("draft_instructions", "Suggest new instructions", "Drafts changes to its role. You approve them."),
    ],
    "Working alone": [
        ("set_goal", "Take on goals", "Keeps working on something you asked for until it is done."),
        ("update_goal", "Record progress on goals", "Ticks off steps and says when it needs you."),
        ("follow_up", "Follow up later", "Comes back once, for a reminder or to check on something."),
        ("write_note", "Write notes", "Keeps drafts, lists and research between tasks."),
        ("read_note", "Read notes", "Looks at what it wrote down earlier."),
        ("calculate", "Calculate", "Works out numbers exactly instead of guessing."),
    ],
    "Overseer": [
        ("list_agents", "See your other agents", "Only used while this agent is the overseer."),
        ("delegate_task", "Give work to other agents", "Only used while this agent is the overseer."),
        ("read_messages", "Read messages with other agents", "Only used while this agent is the overseer."),
        ("draft_agent_setup", "Plan new agents with you", "Drafts a setup for you to check. It cannot create agents."),
        ("request_agent_deletion", "Ask to delete an agent", "Only asks. You always confirm twice before anything is deleted."),
    ],
}
_TOOLS = {"openclaw": _OPENCLAW, "hermes": _HERMES, "genesis": _GENESIS, "antigravity": {}}


def _rows(engine):
    for group, rows in _TOOLS[engine].items():
        for ident, name, about, *blocked in rows:
            yield ident, name, about, group, blocked[0] if blocked else ""


def ids(engine):
    return [row[0] for row in _rows(engine)] if engine in _TOOLS else []


def valid(changes, engine):
    """A non-empty set of on and off choices for tools this engine is known to have."""
    return (
        isinstance(changes, dict)
        and bool(changes)
        and set(changes) <= set(ids(engine))
        and all(type(v) is bool for v in changes.values())
    )


def catalog(engine, state):
    """Rows for the page. An id that is missing from state cannot be switched here."""
    rows = []
    for ident, name, about, group, blocked in _rows(engine):
        enabled = state.get(ident)
        enabled = enabled if type(enabled) is bool else None
        row = dict(id=ident, name=name, description=about, group=group, enabled=enabled)
        if enabled is None and blocked:
            row["note"] = blocked
        rows.append(row)
    return rows


# Drawn as quick settings on the page, and changed under their own names.
QUICK = ("web_fetch", "web_search", "browser", "web")


def switchable(engine):
    """Tools that can work here, as an all-off state for catalog()."""
    return {row[0]: False for row in _rows(engine) if not row[4]} if engine in _TOOLS else {}


def usual(engine):
    """What is on when an agent first starts on this engine."""
    return {"genesis": ids("genesis"), "openclaw": ["session_status"]}.get(engine, [])
