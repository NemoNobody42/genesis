"""A question to the owner, with answers to click.

Modeled on Noesis. Asking ends the task. The answer is an ordinary message from the owner, clicked or typed, so it gives
the agent information and never permission: everything that needs approval still asks for it.
"""

from firewall import Refused

ASK = dict(type="function", function=dict(
    name="ask_owner",
    description="Ask the owner one question and stop until they answer. They see each choice as a button and can always type something else. "
    "Use it when a missing decision changes what you do and you cannot find it out yourself. Put the choice you recommend first. "
    "Call it alone, after the work you can do without the answer. Never ask for passwords or keys, and never use it to get an action approved: actions ask by themselves.",
    parameters=dict(type="object", required=["question", "choices"], properties=dict(
        question=dict(type="string", description="The question with what the owner needs to know to decide"),
        choices=dict(type="array", items=dict(type="string"), description="2 to 6 short answers, each clear by itself")))))
WHO = ("chat", "manage", "goal")  # tasks where the owner is there, or comes back to it


def checked(args):
    question, choices = args.get("question"), args.get("choices")
    if not isinstance(question, str) or not 1 <= len(question.strip()) <= 2000:
        raise Refused("Not asked. Give the question as text, at most 2000 characters.")
    if not isinstance(choices, list) or any(not isinstance(c, str) for c in choices):
        raise Refused("Not asked. Give choices as a list of texts.")
    choices = list(dict.fromkeys(" ".join(c.split()) for c in choices if c.strip()))
    if not 2 <= len(choices) <= 6 or any(len(c) > 120 for c in choices):
        raise Refused("Not asked. Give 2 to 6 different choices of at most 120 characters. For an open question, just ask it in your answer.")
    return question.strip(), choices


class Desk:
    def __init__(self, get, put, log, amend):
        self.get, self.put, self.log, self.amend = get, put, log, amend
        self.origin, self.held, self.goal = "", None, None

    def begin(self, origin):
        """A new task. What the owner writes answers the open question, whatever it says."""
        self.origin, self.held = origin, None
        asked = self.get("question")
        if not asked or origin not in ("chat", "manage", "draft"):
            return None
        # The buttons go away, so the choices stay in the message for whoever reads it later.
        self.amend(asked["message"], "\n\nChoices: " + " / ".join(asked["choices"]))
        self.put("question", None)
        return asked.get("goal")

    def use(self, args, goal=None):
        if self.origin not in WHO:
            raise Refused("Not asked. Nobody is waiting for this task. Decide it yourself if it is safe, or say in your answer what you need.")
        question, choices = checked(args)
        self.held = dict(choices=choices, goal=goal)
        self.log("Asked you a question")
        return question

    def attach(self, message):
        """The answer that holds the question was saved."""
        if self.held:
            self.put("question", {**self.held, "message": message})
            self.held = None

    def choices(self, message):
        asked = self.get("question")
        return asked["choices"] if asked and asked["message"] == message else []
