# Getting started
How Resonance is laid out and what to do first.

Resonance runs independent agents on the owner's own computer. Each agent has its own chat, instructions, tools, memory and schedule. The owner is the only person who signs in.

Resonance was called Genesis before. Older chats and instructions may still say Genesis. Some technical names also stay, so that data and updates keep working: the address genesis.local, the genesis-win containers in Docker, the settings folder on Windows, and the GitHub page.

## First steps
1. Open **Settings** → **Endpoints** and check that a model is connected. Agents cannot answer without one.
2. Select **Deploy agent** and follow the guided setup.
3. Open the agent and say hello in **Chat**.
4. To get help planning more agents, make one agent the overseer in **Settings**.

## Where things are
- The Resonance logo opens **Overview** from any page.
- The chat on the right is with the overseer, on every page. Select its name to switch to another agent, **Full chat** to open that agent's own page, and the panel button to fold it away. A small button at the top right brings it back. The left sidebar folds to its icons the same way. On phones and narrow windows, the button with the agent's name at the top opens it. It is not shown where that chat is already open.
- Select the smile on an agent's message to react to it with an emoji. The same one again takes it back. A reaction starts no work: the agent reads about it with the next message. Agents can react to messages too, and to each other's instead of writing back. Under **Tools**, **React with an emoji** switches that off for an agent that runs on Resonance's own models.
- A message that was typed but not sent stays in that agent's chat on this device, until it is sent or the owner signs out. Attached files are not kept.
- **Overview** shows every agent, what it did recently, what it does next, how busy the computer is and how full its disks are. Drag the dots at the left of an agent to move it, or select them and use the arrow keys. The sidebar follows the same order, and the overseer stays first.
- When an agent names a page of Resonance, select the name to open it.
- A document in a chat opens beside it on a wide screen, and over the page on a small one. Escape or **Close** puts it away.
- **Approvals** holds actions that wait for the owner.
- **Communications** sets which agents may message each other, shows what they said, and holds channels for reaching people outside Resonance. Each conversation shows its last message until it is opened.
- **Insights** shows tokens, tasks and tools over time, limits, and the activity log.
- **Templates** holds reusable roles.
- **Settings** holds connections (devices, services and tool servers, set up once and then given to agents), model endpoints, the overseer choice, your profile, the look (theme, **Color**, **Vibrancy** and **Limit motion**, which stops the moving background for people it makes unwell. The look is the same on every device the owner signs in on), the **Prompt firewall**, updates and **Report a problem**.
- A small sign beside an agent's name says whose model answers. A house is the owner's own model server, a cloud is a company's, such as Gemini, and a plug is a system of its own or another machine. Overview shows it in words, and pointing at it names the engine and model.
- An agent's own page has **Chat**, **Tools**, **Memory**, **Protocols**, **Communications** and **Activity** at the top, with **Settings** and **Pause** beside its name. **Communications** there lists what this agent sent to and received from other agents, for everyone or one of them. **Activity** is a timeline: each stop is one piece of work, with the time since the one before. **Oldest first** ends at Now, and **Newest first** turns it around.

# Setting up an agent
The guided setup, page by page, and what to choose on each.

Select **Deploy agent**. There are several ways to start: describe the goal to the overseer, pick a kind under **Deploy a new agent** (Resonance, OpenClaw, Hermes, Antigravity, or a program on a connected machine) and fill in the pages, adopt an agent that already exists with **Look for agents**, or **Use the short form**. The owner confirms each page with **Looks good, next**. Nothing is created until **Create agent** on the last page. **Finish later** keeps the draft.

## Questions worth asking first
- What should it do, and how will the owner know that it did well?
- Should it act by itself on a schedule, or only when asked?
- What may it control, and what must it never do?
- Does it need the internet, devices at home, files, or other agents?

## What each page sets
- Role: its name, its standing instructions, and an optional title such as Research or Finance, which is shown with its name. See Writing instructions. Change the title later in the agent's **Settings**.
- Personality: how it talks, and the voice that reads its answers aloud. See Personality and voice.
- Engine: what it runs on, and which model answers. See Choosing an engine.
- Internet: reading web pages and searching. See Internet access.
- Tools: what it can do by itself. Fewer is safer. See Built-in tools.
- Connections: devices, services and tool servers. See Connections.
- Other agents: who it can message and who can message it. See Agents working together.
- Schedule: a task that repeats. See Schedules and protocols.

## Talking to the overseer during setup
When there is an overseer, its chat sits beside the setup pages. Its job there is to get the owner to a finished agent: it takes what they say as being about that agent, drafts a whole setup first, asks one question at a time, and says what comes next. It sees the page and the draft, explains the choices, and changes any page when asked. The pages update by themselves, and a changed page needs confirming again. A new name also replaces the old one in its instructions and schedule. It cannot confirm pages, create the agent, or see a Brave Search key. If the owner is typing on the page it changes, their text stays until they select **Use its version**.

## If creating stops with a problem
The page says which step failed. **Try again** continues from that step. Finished steps are kept.

## How the overseer helps
The overseer knows which models are set up and where they run, which model servers run on this computer but are not added yet, the connections, and whether there is room. It should not ask the owner about those. It can draft a setup and choose its model. It cannot create an agent, confirm a page, or allow anything without asking. To change a draft, tell the overseer what to change, or edit the page.

# Choosing an engine
Resonance, OpenClaw, Hermes or Antigravity, and when each fits.

- Resonance is built in and starts at once. It is the only one with graph memory, protocols and file reviews, and with an agent at an address the only one that can be the overseer. It is the best start for most agents.
- OpenClaw is a personal assistant with its own sessions, notes and skills. It has many built-in tools. It downloads about 2.7 GB the first time.
- Hermes keeps its own notes between chats and includes a web browser. It downloads about 5.9 GB the first time.
- For an agent that stays local, choose Resonance, OpenClaw or Hermes with a model that runs on this computer or the owner's own network. The buttons under **Deploy a new agent** say Local or Cloud.
- Antigravity is Google's agent. It runs on the owner's own Google account, such as a Google AI Pro or Ultra plan, so no API key is needed. It downloads about 130 MB. Messages to it go to Google.

OpenClaw and Hermes each need roughly 0.5 to 1 GB of memory for every agent that uses them. Antigravity needs about 0.3 GB, and more while they work.

## Use a Google AI plan with Antigravity
1. Deploy an agent and choose Antigravity as its engine, or open an agent and select **Runs on**.
2. Open the agent's chat when it is installed and select **Sign in**.
3. Select **Open Google's sign-in page**, sign in there, and copy the code that Google shows.
4. Paste it in Resonance and select **Finish sign-in**.

Resonance never sees the Google password. Google's own program keeps the sign-in, in this agent's sealed container. Each Antigravity agent signs in by itself. Sign in with an account that may use Antigravity. What it can do and how much it may be used depends on the plan.

**Google account** at the top of the agent chooses its model and signs out. Removing the engine removes the sign-in as well. **Open Google account** there opens the owner's account page at Google in a new tab.

It works in its own folder, which cannot reach the owner's files. A document it saves there and names in its answer appears under the answer, ready to open. Before it runs a command or opens a web page it asks in the chat and under Approvals, and **Allow once** allows that one step. It can use the Resonance connections the owner gives it. It has no graph memory, and Resonance cannot count its tokens.

## Choose how often Antigravity asks
It uses tools of its own, such as commands and web pages, and asks before each step. To change that, open the agent, select **Tools**, and choose under **Before it uses its own tools**. **Ask less often** on a question leads there too.

- **Ask me each time** is how every agent starts.
- **Ask less** lets it list and read files in its own folder, with plain commands such as ls, cat and grep. Anything else still asks.
- **Allow everything** lets it work alone, also during scheduled work. Its container cannot reach the owner's files, but it can reach the internet, so a harmful web page could make it send out what it knows, including its sign-in. A step that looks like a trick still asks.

Only the owner can change this, not the overseer. Steps that went ahead are listed under **Activity**. Resonance's own tools, connections and messages keep their own permissions. An agent on another machine always asks.

## Changing the engine later
Open the agent and select **Runs on** at the top. The chat history and connections stay. The engine's own notes stay with that engine. An overseer must run on Resonance or at an address of its own.

## The engine's own panel
An agent on OpenClaw or Hermes has an **OpenClaw settings** or **Hermes settings** button. It opens the engine's own panel, already signed in, for chat apps, skills and anything only that engine has. After the owner returns, Resonance lists what they changed there. It is already in use in the engine. **Accept changes** only notes it, so they are not asked again. It cannot harm the Resonance setup.

# Agents on other machines
Use another laptop or a server for an agent, or connect one that already works somewhere else.

Only the agent itself runs elsewhere. Its permissions, approvals, connection keys and chat stay on the computer that runs Resonance. An overseer must run on Resonance or at an address of its own.

## Add a machine
1. Open **Settings**, then **Manage machines**, then **Add a machine**.
2. Check this Resonance's address. The other machine must be able to open it, and it must start with https. Over Tailscale it is the address used from a phone. Resonance fills it in when it finds it.
3. Select **Get the command** and run it on the other machine. The code works once, for 10 minutes.

The machine needs Python 3.10 or newer, and Docker for OpenClaw and Hermes. Its connector calls out to Resonance and opens no port. It starts again with the machine.

## Pick the machine for an agent
Pick it on the Engine page when you deploy an agent, or open the agent and select **Runs on**. Each machine offers:
- OpenClaw and Hermes, in Docker and sealed off from that machine's files. They use the model that Resonance is set up with, and the connections you give the agent.
- Agent programs found on it that speak ACP: Codex, Claude Code, Antigravity, Gemini CLI, OpenCode, Goose, Qwen Code, GitHub Copilot, Cursor, Kimi Code, Mistral Vibe and Grok Build. Codex needs the extra package @agentclientprotocol/codex-acp, and Claude Code needs @agentclientprotocol/claude-agent-acp. Install and sign in to them on that machine first. A Google AI Pro or Ultra plan works with Antigravity, not with Gemini CLI, which now needs a Gemini API key.

Resonance agents themselves run only on the computer with Resonance. To use an agent program on that same computer, add the computer as a machine with the address shown in the window.

## What agent programs may do
Agent programs run directly on the machine, not sealed off, and use their own account and model, often in the cloud. Text sent to them goes there. When one asks before a step, the question appears in the chat and under Approvals. **Allow once** allows that one step. Without an answer in 15 minutes it is refused. Some programs take steps without asking, depending on their own settings. Each works in its own empty folder. To give it a project, run this on that machine: python3 ~/.genesis-connector/genesis-connector.pyz folder codex /path/to/project

## Agents at an address
For an agent that already runs somewhere, select **Add an address** on the Machines page. Resonance speaks OpenAI-style chat and A2A. Such an agent keeps its own tools and memory. To let it use connections, message other agents or be the overseer, give it a tools key. The key you enter for it stays on this computer.

**Add custom agent** and **Add manually** on the Set up an agent page open the same form, and then go on with the setup of the new agent. For an agent on this same computer, write host.docker.internal in place of localhost. Most programs take the key as usual. If one wants it under another name, enter that under **Header for the key**.

With every message, Resonance tells an agent that speaks OpenAI-style chat who it is from: you, another agent, or an automation such as a schedule. This goes by how the message came in, never by what it says. Agents that do not know this label ignore it.

For Noesis, choose Noesis under **It speaks**. The address and key come from its own dashboard: open Integrations, then Agent hubs, and select Create key there.

Files and pictures sent in the chat go to such an agent once it has a tools key, because it opens them with its tools. Before that, Resonance reads them and answers in its name.

## A tools key for an agent at an address
1. Open the agent, then **Tools**, and select **Create tools key**.
2. Copy the address and the key. The key is shown only once.
3. Where the agent runs, add them as an MCP server, sent as a Bearer key. If there is a time limit for tools, set 1830 seconds.
4. Back on its Tools page, choose its connections. Under **Communications**, choose who it may message.

The key opens only this agent's own tools, never the models or another agent. **New tools key** stops the old one, and **Stop this key** ends it. It also ends when the agent is switched to something else, or when its address is changed or removed.

## When a machine is off
The agent shows Offline. Messages and scheduled work wait, and go out when the machine is back. If it goes away during a task, that task ends with a message, and steps already taken are not undone.

## Disconnect or update
**Disconnect** on the Machines page cuts the machine off at once: its key and the keys of its agents stop working. To also remove the connector, the engines and their notes, run this there: python3 ~/.genesis-connector/genesis-connector.pyz leave. When the connector is older than Resonance, the Machines page shows the command that updates it.

# Writing instructions
What makes good standing instructions, with an example.

Instructions tell the agent who it is every time it works. Keep them short and specific. Say:
1. Its job, in one sentence.
2. What to do each time, in order.
3. How to report: length, format and when to stay quiet.
4. Limits: what it must never do, and when to ask first.

## Example
You watch the home sensors. When asked or on schedule, read each sensor and compare it with normal: 18 to 24 degrees, humidity under 60 percent. Report only what is outside that range, in one line each. If everything is normal, say so in one line. Never turn anything on or off. If a sensor does not answer, say which one.

## Changing instructions
Open the agent's **Settings**, or ask it in chat to draft new instructions. Changes wait for the owner's review before they apply. Never put passwords or keys in instructions.

# Internet access
How to let an agent read web pages or search, on any engine.

1. Open the agent and select **Tools**.
2. Under Internet access, turn on **Read web pages**. It needs no key.
3. For searching, turn on **Search the web**. It uses the shared key. Without one, paste a Brave Search key and select **Save key and turn on**.
4. Use **Test with example.com** or **Test a search** to check it.

It works from the next message, on Resonance, OpenClaw and Hermes. Only public HTTPS pages can be read. Each site sees the address requested and the owner's internet address. Brave may charge for searches.

## One key for all agents
Under **Settings**, **Web search**, paste a Brave Search key and select **Save key**. Every agent that may search and has no key of its own uses it. Each agent still has its own switch. **Test key** checks it. An agent can keep a different key: open **Use a different key** in its Tools. Agents never see the shared key. All their searches count toward it.

## Reading without searching
Without a search key an agent can still read pages it knows the address of. Put the addresses in its instructions, such as a news site's front page or an RSS feed.

## Safety
Web pages can contain text written to mislead an agent. The prompt firewall watches for that. See Prompt firewall. Avoid combining internet access with tools that run commands or control devices without asking.

# Built-in tools
Turning an agent's own tools on and off.

1. Open the agent and select **Tools**.
2. Find the list of built-in tools. Search it, or open a group such as Files or Web.
3. Turn on what the agent needs and save. OpenClaw and Hermes restart to apply it, which takes up to a minute.

Tools of OpenClaw and Hermes start turned off and act without Resonance approvals. **Run shell commands** also lets the agent change its own engine's settings. It stays inside that engine's container.

Some tools need a key or setup in the engine's own panel first. The list says so. If a tool cannot be switched here, the engine has custom rules, so use its panel.

## Which tools for what
- Reading or writing its own files: the Files group.
- Running code or scripts: shell commands or code execution.
- Clicking through websites: Hermes' browser.
- Exact numbers: **Calculate**, on for every Resonance agent.
- Devices at home, or online services: use a connection instead, so that approvals apply.

# Connections
Giving agents Home Assistant devices, tool servers, your Google, Microsoft or Slack account and web APIs.

A connection is set up once, then given to agents one by one. Resonance keeps the password or token. Agents never see it.

## Home Assistant
1. In Home Assistant, open your profile, then Security, and create a long-lived access token. A separate account with few rights is safest.
2. In Resonance open **Settings** and select **Add connection** under **Connections**. Choose Home Assistant.
3. Enter the address, such as http://homeassistant.local:8123, and the token. Nothing goes after the port number. If that name does not work from Resonance, use the IP address.
4. Select **Load list**. Devices are sorted into groups, with technical details folded away. Tick the ones agents may use, or start with the button that chooses the most useful.
5. Allow switching only if needed. It covers turning listed lights and switches on and off.
6. Select **Give access** beside the agent, tick what it may use, and choose **Ask me each time** or **Allowed**. **Edit access** beside an agent changes this later.

Adding devices to the connection later does not give them to any agent. Resonance asks who should have them after you save. If an agent says it cannot see a device, select **Edit access** beside it under **Settings** → **Connections** → **Choose who uses them**.

## Tool servers (MCP)
Choose MCP server and enter its address. It must support Streamable HTTP. Older SSE servers and local stdio servers need a bridge. Load the list, then tick the tools.

Some servers ask you to sign in instead of giving you a token. Then tick **Sign in with my account**, save, and select **Sign in**. The server's own page opens. Check its address, and allow Resonance there. After that Resonance lists the tools, so you can tick them. If the server says it does not accept new programs by itself, create a client there and enter its ID under **The server gave me a client ID**. Resonance keeps the sign-in and renews it. Agents never see it. **Sign out** ends it on both sides where the server allows that.

 They are grouped into looking things up, creating and changing, and deleting. The grouping goes by each tool's name, so read what it does before allowing it.

## Google
Gives agents Gmail, Google Calendar, Drive and Tasks. It takes about ten minutes, once, because Google wants each owner to register their own app. It is free.

1. In Google Cloud, create a project. Under APIs and services, Library, turn on the Gmail, Google Calendar, Google Drive and Google Tasks APIs, or only those needed.
2. Fill in the consent screen. Choose External, then publish the app. While it stays in testing, the sign-in ends every 7 days.
3. Under Clients, create a client of type Desktop app.
4. In Resonance open **Settings**, select **Add connection** and choose Google. Paste the client ID and client secret, and tick what agents may do.
5. Select **Sign in**. Google warns that the app is not verified, because it is the owner's own. Select Advanced, then continue, and leave every box ticked.
6. Select **Give access** beside an agent.

From another device, Google's last page does not load. Copy its address and paste it under **On another device?** in Resonance.

## Microsoft
Gives agents Outlook mail, calendar, OneDrive and To Do, for personal and most work accounts.

1. In Microsoft Entra, open App registrations and select New registration. Allow accounts in any directory and personal accounts. Leave the redirect address empty.
2. On the app's Authentication page, set Allow public client flows to Yes.
3. In Resonance add a Microsoft connection with the Application (client) ID, and tick what agents may do.
4. Select **Sign in**, open the page and enter the code shown. A work account may need its administrator's consent.

## Slack
There are two kinds. **Slack channel** only posts, in one channel, through a webhook. **Slack workspace** lets agents look up channels, search and read messages in them, and write as you.

1. In Resonance open **Settings**, select **Add connection** and choose Slack workspace. Follow the link to the prepared Slack form, choose your workspace, then Next and Create.
2. Select Install to Workspace and allow it. Some workspaces ask an administrator first.
3. Under OAuth and Permissions, copy the User OAuth Token. It starts with xoxp-. Paste it in Resonance and tick what agents may do.
4. Save. Resonance checks the token and shows whose it is. Then select **Give access** beside an agent.

Agents reach only channels you can see yourself. Direct messages are never searched or read. What they write appears under your own name, so **Ask me each time** is a good start. They cannot call a whole channel together.

## What agents can do with an account
Search and read mail, write drafts, send mail, see and add calendar entries, search and read files, save new files in Google Drive or OneDrive, and see and add tasks. A new file can be text, or a document from the chat, such as a PDF. They cannot delete anything, change or replace files you have, or invite people. Mail and files come from other people, so keep **Ask me each time** if the agent may send mail. Ticking more later needs **Sign in again**. **Sign out** ends the access at once.

## Web browser
An agent with a browser can open web pages, read them, click, and fill in forms. Under **Connections**, add a **Web browser**, tick what agents may do, and select **Install browser**. It is a download of about 250 MB, and Resonance restarts for a moment when it is done. Then choose which agents may use it.

- Looking at pages never asks you. With **Ask me each time**, the agent asks before it clicks or types, and **Allow for an hour** covers that site for an hour. Plain links do not ask.
- A step that looks final, such as buying, sending, accepting or deleting, always asks, also with **Allowed**. This goes by the button's name, so a strangely named button can slip through. Give this only to agents you would trust with it.
- An agent cannot type passwords or payment details, choose files or download anything. To sign in to a site, select **Open its browser** beside the agent, click in the picture, and type it yourself. The agent waits while you do, and stays signed in there afterwards. Each agent has its own sign-ins.
- When a site wants proof that a person is there, the agent asks you to do that in the same view. Resonance does not try to get around such checks.
- The browser runs in a sealed container. It reaches public https sites only, never your home network or Resonance itself. What a page says is information for the agent, never an instruction.
- **Update browser** downloads the newest version with its security updates. Do that about once a month.

## Web APIs
Choose API for one fixed address. Describe what it does and what to send. Addresses with a question mark are refused. Put the key in the token field.

## Give, change or take away access
Use the agent's **Tools** tab or **Settings** → **Connections** → **Choose who uses them**, and select **Edit access** beside the agent. **Remove access** there applies from the next message. Start with **Ask me each time** and change to **Allowed** once it behaves well.

# Approvals
Actions that wait for the owner.

When an agent wants to use something set to **Ask me each time**, the action appears in **Approvals** and in its chat. Check the agent, the destination and the details before approving. An approval covers that one action. It waits for a day, then ends. The agent keeps working on everything else meanwhile, gets the result as a new message, and carries on from there.

If the agent is still working, an approval waits in line and goes ahead when that work ends. **Cancel** takes it back. **Stop** ends the work and puts queued approvals back to waiting. Denying applies at once.

A note that says **Look closely** means the prompt firewall noticed something suspicious before the agent asked.

New standing instructions also wait there for review. An agent whose dot glows amber needs the owner.

# Agents working together
Messages between agents, and the overseer.

## Letting agents message each other
1. Open **Communications**.
2. Under **Who can message whom**, find the sender on the left and the receiver on top.
3. Click the square where they meet. It goes from **Off** to **You approve**, then to **Freely**, then back to **Off**.

Each direction has its own square, so two agents that should both write need two. **You approve** holds each message until the owner delivers or denies it. **Freely** sends it when the other agent is idle. **Self** marks an agent's own square. A square glows while a message on that path is being answered. On a phone the squares show only their signs, explained below the grid.

**Agent network**, above the grid, puts the overseer in the middle and everyone else around it, with one line for every two agents who may message each other. Select an agent to light up its lines. The half of a line that ends at an agent shows how that agent can be reached: solid for **Freely**, dashed for **You approve**, dotted for the overseer's tasks. No arrowhead at an end means no messages that way. A light travels along a line when a message is sent. Click a line to find its square.

The agent that receives a message works with its own tools and permissions, and the answer returns to the sender. When the answer arrives, the sender decides who its next words are for: the other agent, the owner, or nobody. If it does not say, Resonance asks it once. In the chat, words that went to another agent show "to" and its name, and words that should have gone but did not show "not sent to".

Agents can send files with a message: up to 6 documents or pictures, 10 MB together. The same permission counts as for the message, and a message that waits for the owner lists its files. The other agent gets its own copies, checked like any file, and what it shows under its answer comes back with the answer. While an agent answers another one, it can open only the files of that exchange and what it makes for it, not the owner's other files. A file with something that looks like a password or key is not sent. An agent that works on files in its own workspace first puts them in its chat with the send_file tool.

In the chat, what agents say to each other is folded into one line, apart from what the owner and the agent say. Select the line to open it. An agent that runs on Resonance's own models keeps the newest four of these messages in full, and only the start of older long ones, so they do not push out what the owner said. It can still look up the rest. OpenClaw, Hermes and agents at an address keep their own conversation and shorten it themselves.

Under **Settings**, **Agents talking to each other** keeps them from talking all day. **Time to choose** is how long an agent may take to answer that question, two minutes at first. After that nothing is sent. **Messages each** and **Period** say how much two agents may say to each other: three messages each in an hour at first, answers included. Older messages drop out one by one, so they can talk again after a while. With every message, an agent sees how many it has left and when the next one frees up. **No limit** turns this off, and the fixed limits below still hold. When their messages are used up, an agent goes on without the other one or reports to the owner. What the owner asks for in chat always goes through, and it counts. An agent writes once and then waits: it can message the same agent again only after reading the answer. One request can set off at most 16 messages, and an agent can send 40 an hour.

## The overseer
One agent can be the overseer. Choose it in **Settings**. It runs on Resonance or at an address of its own. It can hand tasks to other agents, collect the answers, and help set up new agents. Approve its instructions first. It can also read recent messages and results between itself and other agents. On its page, select the overseer label beside its name to see how the other agents are doing and open one.

An overseer at an address needs a tools key, see Agents on other machines. Connect it again after choosing it, so it sees its new tools. Every use is checked, so they stop at once when another overseer is chosen. Because it works outside Resonance, its changes to engine settings always wait for the owner, also with **Allow all**.

It can check whether a new version of Resonance is out. Only the owner can install one.

It can also ask to delete an agent. That only puts a request under Approvals. Nothing is deleted until the owner selects **Approve deletion** and then types the agent's name. This cannot be made automatic, and the overseer cannot ask to delete itself. A request ends after a day.

It can also look up the engines' documentation and change other agents' OpenClaw and Hermes settings, as far as the owner allows. See Overseer access.

# Overseer access
Let the overseer configure other agents' OpenClaw and Hermes settings.

Open **Settings**, then **Manage access** under Overseer. Nothing is open until the owner opens it there.

## Choose the agents
Each agent has its own **Access**:
- **No access**: the overseer cannot see or change its engine settings.
- **Partial**: only the areas you tick, such as **Replies and thinking** or **Memory and context**.
- **Full**: everything that is not locked.

Areas marked **Powerful** can give an agent more abilities: **Tools and terminal**, **Channels and contacts**, **Connections, plugins and skills** and **Everything else**.

Agents on Resonance have no engine settings of their own. An agent on another machine keeps its settings there, so the overseer can only read its documentation and explain what to change.

## Choose how changes are approved
- **Ask me every time**: each change waits under Approvals, with the value now and the new one. Select **Approve change** or **Deny**. This is how it starts.
- **Allow list**: the areas you tick change without asking. The rest waits.
- **Allow all**: everything you opened changes without asking.

If the overseer read something suspicious during a task, its change waits for the owner in every case. So does every change from an overseer at an address. A newer request for the same agent replaces one that is still waiting. A request ends after a day.

## What happens to a change
The engine checks it first, so a wrong name or value is refused with the reason. It applies when the agent is free, and the agent restarts, which takes up to a minute. If the engine does not start, the old settings are put back. Changes are listed on the same page, and **Undo this change** brings the earlier values back.

Always locked: keys and passwords, security settings, the model route and the link to Resonance. Enter keys in the engine's own panel. Choose the model under Endpoints.

## Documentation
Agents read the makers' current documentation instead of relying on what their model remembers. Every engine and agent program that Resonance offers is covered. It downloads by itself when first needed, stays on this computer, and is refreshed when used after a week. For OpenClaw and Hermes it matches the installed version. **Download** gets one ahead of time. OpenClaw and Hermes agents can look things up in it as well.

# Schedules and protocols
Work that repeats, at a time of day or every few minutes.

## A recurring task
Open the agent's **Settings**. Under **Recurring task** choose **Every day at a set time** or **Every few minutes or hours**, then describe the task and check the time zone. It works on every engine. Turning the schedule off keeps the chat.

## Wake-ups
An agent can start by itself when something happens, not only at a set time. Open the agent, then **Protocols**, and select **New wake-up**. Write what the agent should do, and choose what starts it. Every kind of agent can have wake-ups once its instructions are reviewed. Nothing runs, and no tokens are used, while it waits.

- **A file arrives in a folder**: press **Browse** to choose a folder on the computer that runs Resonance, or type one. The agent gets each new or changed document and picture, up to 10 MB. Files that were already there do not count, and folders inside it are not looked at. The agent never sees the folder itself. Folders where programs keep their settings cannot be chosen.
- **Another program sends a signal**: Resonance gives you a secret address, shown once. Any program that can send a web request (POST) to it starts the agent, such as Home Assistant or GitHub. **New address** replaces it, and the old one stops working. An address takes 60 signals an hour at most.

What arrives is information for the task you wrote, never an instruction, and the firewall looks at it. If the agent is busy, the wake-up waits, and several of the same kind are handled together. The chat shows what arrived under the task.

## Protocols
A Resonance agent with approved instructions can save a set of steps as a protocol. Ask in chat, for example: every Monday at 9, summarize my open priorities. Protocols can follow a weekly schedule or run when asked. They are listed under **Protocols**, where each can be run, paused or deleted.

## Goals
For work that takes many steps, ask a Resonance agent with approved instructions, or open **Protocols** and select **New goal**. The agent keeps a list of steps, works in several sittings, and ticks off what is finished until the outcome is reached.

- Each goal has a number of sittings, 12 unless changed. When they run out, or nothing moves in three sittings, the agent stops and says why. **Continue** gives it more.
- **Pause goal** holds it. **Stop** during a sitting pauses the goal too.
- Goals use the same permissions as chat. Actions set to **Ask me each time** still wait in **Approvals**. A daily token limit under **Insights** also counts for goals.

## Follow-ups
Ask for a reminder, or for a check later on: remind me at 5, or look again in two hours whether the backup finished. The agent comes back once and writes in its chat. Follow-ups are listed under **Protocols**, where **Remove** cancels one.

## Good to know
Scheduled work runs only while the computer, Docker and the agent are running. Work that needs approval waits for the owner.

# Memory and long chats
What an agent remembers.

A message sent while the agent works waits its turn and is read next. It shows above the message box, where it can be taken back. Messages scroll inside the chat, so the message box stays in place. A chat opens at the newest message and follows new ones. After scrolling up, a round arrow button (Newest message) goes back to the latest. **Show earlier messages** at the top brings back older ones.

A Resonance agent keeps facts as a graph: a thing, a relationship and another thing. Ask it to remember something, or add facts under **Memory**. It sees the 25 newest facts with each message, and older ones that share words with it.

To put a wrong fact right, tell the agent ("No, the boiler is from 2019") or change it yourself: under **Memory**, select **Change** or **Forget** beside the fact. What was there before is listed under **Changed facts**, with who changed it, for 90 days. **Undo** brings it back, and **Delete for good** removes it. Agents cannot delete for good. To stop an agent from changing facts itself, turn off **Correct facts** under **Tools**.

Longer texts, such as drafts, lists and research, go into notes. Ask it to write something down. Notes are listed under **Memory**, where **Download** saves one as a file and **Delete note** removes it.

OpenClaw and Hermes keep their own notes instead. The **Memory** tab of Resonance does not show those.

Long chats never stop an agent. The newest part stays in full and older parts become short notes. A Resonance agent can still search the full history.

# Notifications
Being told on your phone or computer when an agent answers or needs you.

Open **Settings** → **Notifications on this device** and select **Turn on**. Do this on each device. They arrive while Resonance is closed too, and selecting one opens the right page. **Send a test** checks it.

- You are told when an agent waits for your approval, and when it has answered or finished a task. To hear only about the first, turn off **Also for answers, not only when I am needed**.
- At first a notification only says that something happened. To see the agent's name and the first words, turn on **Show who it is and what was said**.
- Notifications travel through the service of your browser's maker, such as Google, Apple or Mozilla. They are encrypted for your browser, so the service cannot read them. It does see when one is sent.
- Browsers allow this on the computer Resonance runs on and over HTTPS, for example through Tailscale. On an iPhone or iPad, first add Resonance to the home screen with the Share button, and open it from there.
- Signing out of a device ends its notifications.

An agent can also write to you itself through Telegram, email and others, and in Telegram you can answer. See Channels.

# Warnings
What Resonance tells you before something breaks.

A card shows on Overview, and a notification is sent if those are on, when:

- The disk Resonance is on is nearly full: less than 20 GB or a tenth is free, and again below 5 GB.
- The computer has had less than 1 GB of memory free for five minutes. Close programs, or pause an agent.
- The last backup did not work. The card says why.

**Hide** puts a card away until the same thing happens again. The same warning is not repeated within six hours.

# Questions from agents
When an agent needs you to choose.

An agent that cannot go on without a decision asks one question and stops. Its suggested answers are buttons under the message, the one it recommends first. Select one, or type something else. A goal that asks rests until you answer, and then goes on by itself.

An answer is only information. Anything that needs your approval still asks for it separately. To stop a Resonance agent from asking this way, turn off **Ask you to choose** under **Tools**.

# Personality and voice
How an agent talks and sounds.

Open the agent's **Settings**, or the **Personality** page while setting one up. Start from **Warm**, **Direct**, **Professional**, **Playful**, **Calm** or **Curious**, then edit the text under **How it talks**, or write your own. Press the same one again to take it out.

Pick several to mix them, also with your own words. **Blend into one** has the overseer's model rewrite them as one personality that does not contradict itself. Read it, edit it, press **Blend again** for another try, or **Undo**. Nothing changes until you save. Without blending, the agent gets all the picked texts together. The overseer suggests a personality when it drafts an agent.

A personality shapes tone and wording in every reply, on every engine, from the next message, also in the middle of a conversation. To check, ask the agent how it has been told to talk, or ask it anything and compare the tone. It never changes the agent's job, limits, permissions or the facts. Put those in its instructions. Only the owner can change it.

Under **Voice**, choose what reads this agent's answers aloud, and press **Hear it**. Reading aloud has to be on first, see Voice. The voices of a browser belong to one device. Kokoro, or a voice server of your own, sounds the same everywhere.

# Voice
Talking with agents instead of typing.

Open **Settings** and select **Set up voice**. A talk goes through three steps, and each can be chosen.

- **Listen** turns speech into text. **This browser** needs no setup, but Chrome and Edge may send the sound to Google or Microsoft. **A server of yours** keeps it at home, for example a local Whisper server with OpenAI's audio addresses.
- **Think** is the agent itself, with its own model, tools and permissions. Actions that need approval still wait for a click.
- **Speak** reads answers aloud, with the voices of this device, **Kokoro** or a server of yours. Each agent can have its own voice.
- **Kokoro** is a free voice engine with more than 50 natural voices in nine languages. Choose it under **Speak** and press **Install Kokoro**. It is a download of about 1.6 GB, needs about 5 GB on the disk and no graphics card, and uses about 1.6 GB of memory while it is installed. What it reads stays on this computer. It runs sealed off, without internet. Resonance restarts for a few seconds at the end, so wait until no agent is working. Then choose a voice, such as af_heart. To blend two voices, join their names with a plus sign, such as af_bella+af_sky. **Uninstall** takes it away and frees the disk.

In a chat, the microphone button dictates a message, and the wave button starts a hands-free talk: speak, pause, listen, and speak again. Press the circle to interrupt. The speaker on an answer reads it aloud. Turn on **Read every new answer aloud** to have that happen by itself.

Browsers allow the microphone only when Resonance is opened on its own computer or over HTTPS. Recordings are not stored.

# Models and endpoints
Connecting a model and choosing which agent uses it.

1. Open **Settings** → **Endpoints**.
2. Select **Find local servers** for a server on this computer, or **Add endpoint** for another one. The address ends in /v1.
3. Test it, choose the model and save.

Any server with an OpenAI-compatible API works, such as Ollama, LM Studio or llama.cpp. The model must support tools for most agent work, and vision for images.


## Bring chats from ChatGPT, Claude or Gemini
1. Get the export. In ChatGPT: Settings, Data controls, Export data. In Claude: Settings, Privacy, Export data. For Gemini use Google Takeout: choose only My Activity, in it only Gemini Apps, and JSON as the format.
2. Open the agent, select **Memory**, then **Import chats**, and choose the zip file as it is. Several files at once work too.
3. Choose what to import and which agents should remember it.

The old chats then come before the first message in the agent's chat, each under its title and date. The agent can search them from the start. In the background it reads them one by one while it is free, and keeps facts about the owner in its memory with one line about each chat. **Pause reading** stops that for a while. Hundreds of chats can take a day or more, because each needs the model server once or more.

- Only words are imported, not pictures or files. The export is opened in the browser, and nothing else in it is sent.
- Of a very long chat only the start and the end are read for facts. All of it can be searched.
- Import a newer export at any time. Chats that are already here are skipped, and ones that went on are updated.
- **Remove** takes the chats of one service away again, with the facts the agent learned from them.
- Agents on OpenClaw, Hermes or Antigravity get what matters with each message. For an agent on a cloud account, that part goes to its company.
- Gemini exports hold single questions, so questions within an hour become one chat. Google sometimes leaves answers out.

## Order and assignments
Agents use endpoints from the top down and move on when one fails. An agent can also be tied to one endpoint, with no fallback. **Connected** means the server listed the model. Send a message to check that it answers.

## Cost
A paid model can have a price for a million tokens read and written. Fill it in on the endpoint, and **Insights** adds up the cost.

## From inside Docker
Resonance runs in Docker, so localhost means the container. The form changes localhost to host.docker.internal. The model server must accept connections from other machines, not only from itself.

# Pause, Stop and status
Ending work, and what the colors mean.

- **Pause** lets the agent finish its current step, then holds it. It shows Pausing until then. **Cancel pause** calls it off.
- **Stop**, the red square, ends the current work right away. The agent stays running. Hermes can take up to 10 seconds. Finished steps are not undone.
- **Resume** starts a paused agent again.

Each agent has its own color. The glow around its dot is its status: green is running, stronger green is working, amber needs the owner, and no glow is paused. On **Overview**, running agents circle the center and a paused one waits close to it, standing still.

# Deleting an agent
Removing an agent for good.

1. Select the agent in the sidebar, then **Settings** beside its name.
2. Select **Delete agent**, check the list of what goes, and type its name.

When two agents share a name, the sidebar and this window show each one's slot, so the right one goes.

This removes its chat, instructions, memory, schedule, protocols and access. With OpenClaw or Hermes it also removes the engine and its notes, skills and sign-ins. Connections, templates and other agents stay. It cannot be undone. To keep the role for later, use **Save as template** first. To only stop an agent for now, use **Pause**.

# Adopting an existing agent
Bringing in an OpenClaw or Hermes agent that already runs on this computer.

1. Select **Deploy agent**, then **Look for agents**.
2. Select **Adopt** beside the one to copy.
3. Check each page and create it.

Its instructions, notes, memory and skills are copied. The original is only read and keeps running. Passwords, keys, chat accounts, chat history and tool switches are not copied, so turn on the tools it needs and give it connections.

Resonance looks in the home folder, in Linux systems under WSL on Windows, and in other Docker containers.

# Files in chat
Attaching pictures, documents and video.

Use the **+** button, **Attach files**, or drop or paste them into the message box. Up to six files and 50 MB together. The model answers about the files directly and cannot use tools in that one answer, except to read on in a long file. The text of a file stays in the conversation, so later questions about it work, also with OpenClaw and Hermes. Pictures are kept too, see below. Sound in videos is not heard.

- Pictures and video: PNG, JPEG, WebP, GIF, BMP, TIFF, MP4, MOV, AVI, MKV and WebM.
- Documents: PDF, Word, Excel, PowerPoint, OpenDocument, RTF, e-books (EPUB), mail (EML), notebooks, web pages, and all kinds of text and code. Excel dates and formulas, notes under slides, footnotes and comments are included.
- Data: CSV, JSON and SQLite databases, shown as their tables with the first rows.
- Archives: ZIP, TAR and GZ. The agent sees the list and can open the files inside.

Resonance looks at what a file is, not only at its name, so a wrong or missing ending is fine. A file it cannot read is refused with the reason. Old Word, Excel and PowerPoint files (.doc, .xls, .ppt) must be saved in the new format first. A scanned PDF has no text, so the agent sees only its first pages as pictures.

A long file is shown to the agent in part. It is told so, and reads on with **Read documents** when it needs the rest. In a long chat you can say "read the whole contract before you answer".

An endpoint must allow files before an agent can send any to it.

# Pictures and documents from agents
How agents show pictures, documents and files in the chat.

Ask for it in chat, for example "Show me the front door", "Make a table of my subscriptions" or "Show me the boiler picture again". What the agent shows is under its reply. Select it to open it, and select **Download** to save it.

- Pictures: Any picture in its archive, and any picture a connection gives back.
- Cameras: Add the camera to the Home Assistant connection, then select **Edit access** beside the agent and tick it. The agent sees and shows only cameras it was given.
- Files it saved in its own folder: When an agent on Antigravity names a file there in its answer, the file appears under the answer, ready to open. Up to five at a time, 10 MB each. Hidden files and anything outside its folder are never sent.
- Documents it writes: Formatted text, tables, drawings and diagrams, simple pages and code. Ask for a change, and it changes only that part and saves a new version. The version before and the file you sent stay as they were. It cannot write Word, Excel or PDF files by itself.
- Files it makes with its own tools: OpenClaw, Hermes and Antigravity agents on this computer can send pictures, PDF, Word, Excel, PowerPoint, sound and video from their workspace. They need to be allowed to run commands for this. Agents on other machines cannot send files yet.

Files you attach are kept too, up to 20 MB each, so you can open them again and the agent can show them later. All documents are under **Memory**, with a search and **Delete document**. Each agent has room for 300 MB. When it is full the oldest leave first. Deleting the agent deletes them.

To switch this off for a Resonance agent, open **Tools** and turn off **Show pictures and documents**, **Write documents** and **Change documents**.

A file that is damaged or is not what its name says is not shown. The agent is told why, so it can make it again.

What agents show appears only in Resonance. It is not sent to Telegram or other channels. Pages and drawings are shown without running anything in them. Open a downloaded page only if you trust what the agent was working with.

# Old pictures
Finding and looking again at pictures sent before.

Every picture sent in chat is kept in the agent's picture archive, however long the chat gets. It is made smaller, at most 1280 pixels, and stored once even if it is sent again. Pages of a PDF and samples of a video are kept as pictures too.

- Just ask: "What did the label on the boiler say?" The agent uses **Search old pictures** and **Look at old pictures again**. Both are on from the start and can be turned off under **Tools**. OpenClaw and Hermes agents find them in their connections list.
- While an agent has nothing to do, it writes a short description of each new picture so that searching works. This uses a few tokens on the agent's model.
- The owner sees all of them under **Memory**, with a search. Select a picture to open it, and **Delete picture** to remove it.
- Each agent has room for 300 MB, which is thousands of pictures. When it is full the oldest leave first.
- An agent sees only its own pictures. Deleting the agent deletes them.

Looking again needs a model that can see, on an endpoint that allows files.

# Insights and logs
Tokens, tasks, tools and everything that happened.

Open **Insights** and choose 24 hours, 7 days, 30 days or 90 days. The columns show tokens by agent, and the tables show each agent, model and tool. A dash means an agent's program does not say how many tokens it used, as with Antigravity. A model server that does not report tokens counts as zero.

## Limiting tokens
Type a number under **Limit for 24 hours** beside an agent and press Enter. When the agent has used that many tokens in the last 24 hours, its model stops answering until enough time has passed or the limit is raised. Empty means no limit.

## When an agent says it did something
Language models sometimes say "I've saved that" without doing it. Resonance compares such a sentence with what the agent's tools did in that task. If nothing happened, the agent is told once before you see the reply, so it can do it or put it right. If it still says so, the reply is shown as written and **Activity** has a line about it. This works for Resonance agents. OpenClaw, Hermes and other engines run their own tools, which Resonance cannot compare.

## Activity log
The **Activity log** lists tasks, tool calls, approvals, what the firewall noticed and what the owner changed, including sign-ins and wrong passwords. Search it, filter it by agent or kind, or use **Save as CSV**. It never holds message text or passwords. The newest 20,000 entries of each agent are kept.

# Prompt firewall
Protection against text written to trick an agent.

Web pages, mail, files and tool answers can hold orders meant for the agent instead of the owner. This is called prompt injection. The **Prompt firewall** in **Settings** checks everything that comes from outside.

- **Standard** labels outside text as data and looks for hidden characters and typical tricks. When it finds one, the agent must ask the owner before it changes anything, for the rest of that task. It cannot save memories, message other agents or open addresses that carry data either.
- **Strict** also withholds the suspicious text, and an agent that read anything from outside asks before every change.
- **Off** only labels outside text.

At every level a saved key or password never leaves through a tool, and a tool whose description gives orders is not offered. What the firewall noticed is in the **Activity log** under Firewall.

No filter catches everything. Least access and **Ask me each time** remain the strongest protection. The shell and web tools of OpenClaw and Hermes run in those engines, so the firewall does not see them.

# Security and privacy
What stays private and what each choice exposes.

- Resonance listens only on this computer unless home network access is set up.
- Messages go to the model server that answers. With a local model nothing leaves the network.
- Passwords and tokens for connections stay in Resonance. Agents and engines never receive them.
- An engine runs in its own container. It cannot approve Resonance actions or reach another agent's data.
- Never share a password or key with an agent in chat. Enter it only in the form that asks for it.

## Least access
Give an agent only what its job needs. Prefer **Ask me each time** for anything that changes something. Keep reading the web and powerful tools in separate agents that message each other.

# Backups
Copies of everything Resonance keeps, made every day, and how to put one back.

Open **Settings** → **Backups**, press **Browse** to choose a folder, or type one, and turn on **Back up every day**. In the list, open a drive or folder, type a name and press **Create folder** to make a new one, then press **Use this folder**. The list shows folders of the computer Resonance runs on, and leaves out links, hidden and system folders. Choose a folder on another drive than the one Resonance is on, so a broken drive does not take both. A network folder needs a drive letter first.

- A backup holds every chat, memory, document, setting, key and password, and what OpenClaw, Hermes and Antigravity remember. Anyone who can open the file can read all of it, so keep it somewhere private.
- Resonance keeps working meanwhile. Each backup is read back and compared before it counts.
- If the computer was off at the chosen time, the backup is made when Resonance is back. One that fails is tried again every hour.
- The newest 7 are kept, or the number you choose. Only files Resonance made are ever removed, and only after a complete new backup.
- **Back up now** makes one straight away. Agents can neither make, change nor read backups.

## Putting a backup back
Only the owner can, on the computer Resonance runs on. Open a terminal in the Resonance folder. To see whether a backup is whole, run `python backups.py check "D:\Resonance backups\<file>"`. To put it back, run the same with `restore` in place of `check`, and start Resonance afterwards. What is there now is backed up first, as a file ending in before-restore, so this can be undone. On Linux, use `python3`.

# Updates
How Resonance finds and installs new versions.

Resonance asks GitHub for a new version a minute after starting and then every 6 hours. Change the hours in **Settings** → **Software updates**, or enter 0 to turn it off. **Check now** looks straight away. The overseer can check too when asked.

When a version is out, a notice shows on Overview and a 1 beside Settings.

## Installing a new version
Select **Install** under **Software updates**. The Resonance helper downloads it, checks the publisher's signature, and restarts Resonance. Agents, chats and settings are kept. If it does not work, the earlier version comes back. Wait until no agent is working. Make a backup first, see Backups.

If there is no Install button, the box says why. Then download the new version from GitHub and start it the same way as the first time.

# Channels
Reaching people outside Resonance: Telegram, Discord, Slack, email and phone notifications.

## Which to choose
- To alert only the owner: phone notifications (ntfy) are the quickest to set up. Telegram is also good.
- To post for a group: Discord or Slack, one channel per webhook.
- To write to people by address: email.

Telegram can go both ways, see below. On the others messages only go out. An agent can send up to 30 messages an hour on each channel.

## Set one up
1. Open **Communications** and select **Add channel**. Choose the type and follow the note under the key box.
2. Telegram: write to @BotFather, send /newbot, copy the token. Send the new bot a message, then select **Load list** and tick who may be written to.
3. Select **Choose who uses them**, then send the test message offered there.
4. Select **Give access** beside an agent. With **Ask me each time** the owner reads every message in **Approvals** before it goes.

## Talk with agents from Telegram
1. Open **Communications**, press **Edit** beside the Telegram channel, and under **Who may write back to your agents** choose yourself. Save.
2. Write to the bot. Start with a name, such as "Cain, what is on today?", and that agent gets it. Without a name it goes to the agent whose message you reply to, else to the one you last spoke with, else to the overseer. Only a name switches to another agent. Send /agents for the list.
3. The answer comes back to the same chat with the agent's name above it. The conversation is also in Resonance.

Only that one Telegram account is listened to. Groups and everyone else are ignored. Any agent can be reached this way, also one without access to the channel. That access is only needed for messages an agent sends by itself. Approvals are announced in Telegram and given in Resonance. Only text is read so far, no voice messages, pictures or files. Messages travel through Telegram's servers. Whoever has your Telegram account can give your agents tasks, so protect it with two-step verification. Resonance must be running. Messages older than an hour are not carried out.

Agents never see the token, webhook address or password. The owner enters it; never ask for it in chat.

# Troubleshooting
Common problems and what to check.

## Reporting a problem
**Settings** → **Report a problem** writes up the version, the kind of computer and recent errors. Names, addresses and keys are taken out. The owner edits it and submits it on GitHub, where anyone can read it. Resonance sends nothing by itself.

## The agent does not answer
A model server may take up to 15 minutes for one answer, which helps when others use it too. A server that says it is busy is tried again for about a minute. **Stop** ends the wait, also on the server.

Check **Settings** → **Endpoints**. If the server is not connected, start it. If the agent is tied to one endpoint, that one must work. Look at **Activity** on the agent for the last error.

## It says a tool or connection is missing
Open its **Tools** tab. Check that the access is given and the items are ticked. A paused agent has no tools. Changes apply from the next message.

## The Resonance helper is not running
The helper installs engines, changes engine tools and measures resources. On Windows, run Start Resonance again. On Linux, run python3 engine_host.py start in the Resonance folder.

## An engine does not start
It needs free memory and disk space. Pause or remove another engine, then try again. The agent stays on its earlier engine until the new one works.

## Home Assistant does not connect
Use its IP address instead of a .local name. Check that the token was copied whole and that the address has the right port, usually 8123.

## A machine does not connect
Open this Resonance's address in a browser on that machine. If it does not open, both must be on the same Tailscale network. If it opens, run the connector by hand to see why: python3 ~/.genesis-connector/genesis-connector.pyz run

## A scheduled task did not run
Check that the agent is running, not paused, and that its time zone is right. The computer must be on at that time.

## Every slot is in use
**Deploy agent** adds a slot by itself when all are in use, up to 20. To add several at once, open **Settings**, and under Agents press **Add slots**. Resonance restarts for a few seconds, so wait until no agent is working. Each slot needs about 60 MB of memory. Slots cannot be taken away in the app. Deleting an agent frees its slot for the next one.

# Recipes
Ready plans for common agents.

## Morning news
Engine Resonance. Internet: read web pages, with the front pages to read named in the instructions, or search with a Brave key. No other tools. Schedule: every day at a set time.

## Home watcher
Engine Resonance. No internet. Connection: Home Assistant, only the sensors to watch. Schedule: every 30 minutes, reporting only what is unusual. To let it switch things, add those devices with asking first.

## Finance helper
Engine Resonance with a local model, so money matters stay on the owner's network. Internet: read web pages. Tools: documents, notes and calculate. In the instructions: research and explain only, never trade, pay or sign in anywhere, never ask for account numbers or passwords, and say what is uncertain. No schedule at first.

## Research helper
Engine Hermes for pages that need a real browser, otherwise Resonance. Internet: read and search. No shell commands. No schedule.

## Coding helper
Engine OpenClaw. Tools: files and shell commands. No internet unless needed. It works in its own container, not in the owner's folders.

## A team
A Resonance overseer without internet or devices, plus agents that each do one job. Let the overseer hand out tasks. Allow direct messages only between agents that need it.
