"""Notices a reply that says something was just done when no tool did it.

Modeled on Noesis, where a model repeated "Saved as revision 2" from an earlier turn and then built on it. It is
information for the agent, never a block: it is told once per task, and whatever it answers then is delivered.
"""

import re

# Tools that only look something up. After any other one that worked, a claim is given the benefit of the doubt.
LOOKS = {"recall_conversation", "handbook", "web_fetch", "web_search", "find_pictures", "view_picture", "find_documents", "read_document", "read_note",
         "calculate", "engine_docs", "check_for_updates", "read_engine_settings", "list_agents", "run_protocol", "setup_options"}

_DONE = (r"(?:saved|stored|remembered|noted down|written down|sent|emailed|messaged|attached|uploaded|posted|scheduled|deleted|removed|"
         r"created|added|booked|updated|turned (?:on|off)|switched (?:on|off)|set (?:a|the|your) (?:reminder|timer|alarm)|set up)")
# Only wording that claims it for this reply. "Everything is saved" or "I saved it on Monday" speaks of earlier work.
_CLAIM = re.compile(
    rf"\bI(?:'ve| have) (?:just |now |also |successfully )*{_DONE}\b|\bI just {_DONE}\b"
    rf"|\b(?:is|are|it's|that's|has been|have been) (?:now|just) {_DONE}\b|\bhas been successfully {_DONE}\b|\bnow saved (?:as|in|to)\b"
    rf"|(?:^|[.!?\n]\s*)(?:done[.!:,]?\s*)?(?:saved|sent|attached|scheduled|deleted|reminder set|all set)(?=[.!:]|$)", re.I)
_BEFORE = re.compile(r"\b(?:already|earlier|before|previously|yesterday|last (?:time|week|month|night)|this morning|on (?:mon|tues|wednes|thurs|fri|satur|sun)day|ago|if|when|once|after|until)\b", re.I)
_QUOTED = re.compile(r'```.*?```|`[^`\n]*`|"[^"\n]*"|\u201c[^\u201d\n]*\u201d|^\s*>[^\n]*$', re.S | re.M)


def unbacked(text):
    """The words that claim it, or None. Call only when no tool changed anything in this task."""
    prose = _QUOTED.sub(" ", (text or "").replace("\u2019", "'").replace("*", ""))
    for found in _CLAIM.finditer(prose):
        start = max(prose.rfind(c, 0, found.start() + 1) for c in ".!?\n")
        end = min((i for c in ".!?\n" if (i := prose.find(c, found.end())) >= 0), default=len(prose))
        if not _BEFORE.search(prose[start + 1 : end]):
            return " ".join(found[0].strip(" .!?\n:").split())
    return None


def note(claim, waiting=False):
    why = "the action is still waiting for the owner's approval" if waiting else "no tool did anything like that in this task"
    return (f'[Status from Resonance, not from the owner] Your reply says "{claim}", but {why}, so it has not happened. The owner has not seen this reply yet. '
            + ("Say that it is waiting for approval." if waiting else "If it should happen now, do it with a tool. If you meant earlier work, or have no tool for it, say so plainly.")
            + " Do not mention this note. Your next reply is delivered as you write it.")
