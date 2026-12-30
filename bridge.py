#!/usr/bin/env python3
"""Bridge: a small incident-command game. Everything in it is fictional.

  python3 bridge.py                 play a random night
  python3 bridge.py --seed 7        play a particular night again
  python3 bridge.py --script "log, look db, page db"   play from a string
  python3 bridge.py --selftest      check the rules and compare two bots
"""
import argparse
import difflib
import os
import random
import re
import shutil
import statistics
import sys

__version__ = "0.1.0"
FEEDBACK = "https://github.com/brackettmj/incident-bridge-game/issues/new/choose"

SERVICES = ("web", "checkout", "payments", "db")
OWNERS = {"web": "Ines", "checkout": "Tomas", "payments": "Wren", "db": "Okafor"}
VERBS = ("rollback", "restart", "failover")
SETTLE = 4          # minutes before a change shows its effect
UPDATE_EVERY = 12   # minutes leadership waits before joining the bridge
PATIENCE = ((45, 12), (60, 9))   # (impact under this many minutes, wait this long), else 6
ASK_AGAIN = 5       # minutes before an ignored vice president asks again
SEV1_ERRORS, SEV1_IMPACT = 40, 60   # percent failing, or minutes of impact: either makes it a Sev 1
SEV1_ASK = 3        # how often senior leaders ask on a Sev 1, and all the quiet an update buys
PUSHY = 0.75        # share of nights they behave that way. Usually, not always
SECOND = "Sana"     # the secondary call leader, who briefs senior leaders so you do not have to
HANDOFF = 3         # minutes to get them up to speed
UNHELPFUL = [
    "Is this a cyberattack?",
    "Can we get more people on this call?",
    "Why didn't we catch this sooner?",
    "Is this the same thing as last quarter?",
    "Can someone walk me through how checkout works?",
    "Can we just restart everything?",
]
ORDERS = 40         # orders a minute
TIME_LIMIT = 90
HEAD_START = 21     # customers were hurting from 01:53, before anyone took the bridge

# fix, true change-log line (or None), what the owner sees, aftermath line
NIGHTS = [
    (("rollback", "checkout"), "01:52 checkout: config only, retry limit 3 -> 30",
     "Every failed call is being retried thirty times. We're flooding ourselves.",
     "A config-only change turned small failures into a flood of retries."),
    (("rollback", "web"), "01:47 web: release 418, new basket page",
     "The new basket page sends an empty currency field. The old one didn't.",
     "Release 418 dropped the currency field from some baskets."),
    (("restart", "db"), None,
     "One session has held a lock on the orders table since 01:50. It won't die politely.",
     "A stuck session held a lock on the orders table. Nothing had been deployed."),
    (("failover", "payments"), None,
     "Our card provider's east endpoint is timing out. West answers fine.",
     "The card provider's east endpoint went bad. Nothing of ours had changed."),
    (("failover", "db"), None,
     "The primary's disk is throwing read errors. The replica is healthy and caught up.",
     "The primary database disk was dying. Nothing had been deployed."),
    (("restart", "checkout"), None,
     "Memory has climbed for nine days straight and it's at the ceiling. Same build all along.",
     "A slow memory leak hit the ceiling after nine days."),
]
DECOYS = [
    "00:31 web: release 417, footer links",
    "01:10 payments: log level info -> warn",
    "01:38 db: nightly backup finished, normal duration",
    "01:44 checkout: alert threshold edited, no code",
    "01:55 web: image cache cleared",
]
HEALTHY = {
    "web": "Pages are quick. Nothing odd in the last two hours.",
    "checkout": "Our side is clean. We're failing because something we call is failing.",
    "payments": "Cards go through normally when a request reaches us.",
    "db": "Load, locks and disks all look like any other night.",
}


# The alarm says the same thing whether its service is the cause or a casualty.
ALARMS = {
    "web": "page errors above 5%",
    "checkout": "failed orders above 10%",
    "payments": "card approvals below normal",
    "db": "query time above 2 seconds",
}
CASUALTY = {
    "web": "Pages are slow because they're waiting on something behind us. We're not the source.",
    "payments": "Approvals are down because fewer good requests reach us. The ones that do go through.",
    "db": "Queries are queuing, but that's what is being sent at us. Locks and disks are fine.",
}


# --- plain sentences -> commands. No model: patterns, and a question when unsure.
SERVICE_WORDS = {
    "web": r"web|website|web ?site|site|front[ -]?end|ines",
    "checkout": r"checkout|cart|tomas|thomas",
    "payments": r"payments?|cards?|wren",
    "db": r"db|dbs|databases?|okafor",
}
INTENTS = {
    "rollback": r"roll(ing)?[ -]?back|roll\b.*\bback|revert|undo|back(ing)? (it |that |this )?out|"
                r"put\b.*\bback|(pull|take out) (that|the|your) (change|release|deploy)",
    "restart": r"restart(ing)?|reboot|bounce|recycle|kill (it|that|the)",
    "failover": r"fail(ing)?[ -]?over|fail\b.*\bover|switch\b.*\b(over|to)|move\b.*\bto (the )?(west|replica|backup|standby)",
    "close": r"close|resolve|root cause|at fault|to blame",
    "page": r"page|join|(hop|jump|dial|come) (on|in|into|onto)|paging|call|wake|contact|ping|reach out|escalate|talk to|speak (to|with)|bring in|bring\b.*\bin|"
            r"get\b.*\b(on|in|here|up|online|bridge|call)|need\b.*\b(on|here|bridge|call)|help from",
    "second": r"^second$|(second|secondary|backup|deputy|another|co|2nd)[ -]?(call |incident |bridge )?(leader|lead|commander|ic|manager)|"
              r"secondary|deputy|sana|(someone|somebody)( else)?( to)? (update|brief|handle|inform|talk to|keep|manage)|"
              r"(leaders|leadership|execs?|executives?|vp|them)\b.*\boff\b.*\b(bridge|call)",
    "update": r"updates?|(tell|notify|brief|inform|let)\b.*\b(leadership|leaders|execs?|executives?|vp|vice president|"
              r"management|boss|stakeholders)",
    "log": r"logs?|change ?log|changed?|changes|deploy(s|ed|ments?)?|releases?",
    "alarms": r"alarms?|alerts?|alerting|what's red|what is red",
    "wait": r"wait|hold on|stand by|give (it|them)|sit tight",
    "look": r"look(ing)?|check|show|see|graphs?|dashboards?|metrics|investigate|inspect|examine|ask|"
            r"status|how is|how's|how are|what's (wrong|up|happening|going on)|what is (wrong|happening)",
    "help": r"help|commands?|options|instructions|what can i (do|say)",
    "quit": r"quit|exit|hand over",
}
RISKY = VERBS + ("close",)
NEEDS_SERVICE = RISKY + ("page", "look")
NO = r"\b(don't|dont|do not|never|not|no|stop|avoid|without|hold off|instead of|rather than|can't|won't)\b"
ASKING = (r"^(did|has|have|had|was|were|is|are|why|what|who|when|which|how|if)\b|"
          r"\b(should|what if|would|might|maybe|already|did)\b")
NUMBERS = {w: i for i, w in enumerate("one two three four five six seven eight nine ten".split(), 1)}


def find_services(text):
    if re.search(r"\b(everyone|everybody|every (team|service|owner)|all (the )?(teams|services|owners)|"
                 r"all of them|all four)\b", text):
        return list(SERVICES)
    return [s for s in SERVICES if re.search(rf"\b({SERVICE_WORDS[s]})\b", text)]


# Who is being spoken to: "hey tomas ...", "checkout team, ...", "ask tomas to ..."
WHO = "|".join([*(o.lower() for o in OWNERS.values()), "thomas",
                *(rf"(?:{w}) (?:team|folks|owner|people)" for w in SERVICE_WORDS.values())])
GREETING = r"(?:(?:hey|hi|hello|ok|okay|thanks|thank you|alright|right|so|yo|please|the)\s+)*"
SPOKEN_TO = re.compile(rf"^{GREETING}({WHO})\b(?!')|\b(?:ask|tell|have|get)\s+(?:the\s+)?({WHO})\s+to\b")
# Where a request ends and the reasoning behind it starts.
REASON = (r"\b(?:about|because|since|regarding|when|which|matching|matches|so (?:we|that|i)|to see|"
          r"as it|it (?:looks|seems|might|may|could)|that (?:\w+ )?(?:seem\w*|look\w*|match\w*|lines?|might|may|"
          r"could|went|was|is|came|happened|shipped|started|caused))\b")
REQUEST = r"\b(?:can|could|would|will) (?:you|we|someone|somebody)\b(?: please)?|\bplease\b|\bgo ahead\b"


def spoken_to(text):
    """(service of whoever is addressed, or None; the rest of the sentence)."""
    m = SPOKEN_TO.search(text)
    if not m:
        return None, text
    return find_services(m[1] or m[2])[0], (text[:m.start()] + " " + text[m.end():]).strip(" :?-")


def intents(text):
    return {v for v, pattern in INTENTS.items() if re.search(rf"\b({pattern})\b", text)}


def read_clause(text, earlier, focus, verb_before, to=None, here=None, log=()):
    """One clause -> (commands, None) or (None, what to say back).
    earlier: service named in this line. to: service whose owner is addressed. here: owners present."""
    says = (lambda words: f'{OWNERS[to]}: "{words}"') if to and to in (here or ()) else (lambda words: words)
    head = re.split(REASON, text)[0]
    request = head if intents(head) else text
    found = intents(request)
    services = find_services(request) or ([] if to else find_services(text))
    pronoun = re.search(r"\b(it|them|they|that|their|its|him|her)\b", text)

    if "second" in found and not services:
        if re.search(r"^(who|what|why|which|is|are|did|do|does|has|should)\b", text):
            return None, f"That's your call. If you want it, say \"{SECOND}, please brief senior leaders\"."
        return ["second"], None
    if len(found) > 1:
        found.discard("help")
    if "alarms" in found and (len(found) > 1 or services or to):
        if found == {"look", "alarms"} and not services and not to:
            found = {"alarms"}
        else:
            found = found - {"alarms"} or {"look"}
    if len(found) > 1 and "log" in found and (services or to or found != {"look", "log"}):
        found.discard("log")
    if len(found) > 1 and not found & set(RISKY) or found == {"look", "page"}:
        for v in ("update", "page", "log", "wait"):
            if v in found:
                found = {v}
                break
    if len(found) > 1:
        return None, says(f"I heard more than one thing there ({', '.join(sorted(found))}). Which first?")
    if not found:
        if services and verb_before:
            found = {verb_before}
        elif to and re.search(r"\?|^(is|are|do|does|any|why|what|how|where)\b|"
                              r"\b(seeing|think|know|find|found|happening|tell me|talk to me|going on)\b", text):
            found = {"look"}
        elif to and here is not None and to not in here:
            return None, f"{OWNERS[to]} isn't on the bridge yet. Page them first."
        elif to:
            return None, says(f"What do you need from me? I can tell you what I'm seeing, "
                              f"or roll back, restart or fail over {to}.")
        elif services and re.search(r"\?|^(is|are|why|what|how)\b", text):
            found = {"look"}
        elif services:
            return None, f"What do you want done with {services[0]}? Look at its graphs, or talk to {OWNERS[services[0]]}?"
        else:
            return None, ("Nobody's sure what you're asking for. Try \"what changed tonight\", \"check the web graphs\"\n"
                          "  or \"Tomas, can you join the bridge?\"")
    verb = found.pop()

    if verb == "wait":
        number = re.search(r"\b(\d+|" + "|".join(NUMBERS) + r")\b", text)
        if not number:
            return ["wait"], None
        n = NUMBERS.get(number[1]) or int(number[1])
        return [f"wait {max(1, min(10, n))}"], None
    if verb not in NEEDS_SERVICE:
        return [verb], None

    if to and verb in VERBS + ("look",):
        others = [x for x in services if x != to]
        if here is not None and to not in here:
            return None, f"{OWNERS[to]} isn't on the bridge yet. Page them first."
        if others and verb in VERBS:
            return None, says(f"That's {OWNERS[others[0]]}'s to do, not mine. I only have {to}.")
        services = services if others else [to]
    elif to and not services and verb == "page":
        services = [to]
    if not services and verb in VERBS:
        # "roll back the 01:52 change", or only one person there to be talking to.
        times = re.findall(r"\b\d{1,2}:\d\d\b", text)
        services = [e.split()[1].rstrip(":") for e in log if e.split()[0] in [t.zfill(5) for t in times]]
        if not services and not times and not earlier and here and len(here) == 1:
            services = list(here)
    if not services and pronoun:
        # Across lines, "it" is good enough to look or page, not to change or blame something.
        guess = earlier or (focus if verb not in RISKY else None)
        services = [guess] if guess else []
    if not services:
        if verb == "close":
            return None, f"Which service was at fault? {', '.join(SERVICES)}"
        if verb in VERBS and here:
            return None, f"Who's that for? On the bridge: {', '.join(OWNERS[x] for x in here)}."
        return None, f"{verb} which one? {', '.join(SERVICES)}"
    if verb in RISKY and len(services) > 1:
        return None, f"{verb} which one? I heard {' and '.join(services)}."
    return [f"{verb} {x}" for x in services], None


def understand(line, focus=None, here=None, log=()):
    """A typed line -> (commands, None), or (None, reply). All or nothing, so nothing half-runs."""
    text = " ".join(line.lower().replace("\u2019", "'").split())
    if text == "?":
        return ["help"], None
    # Typos in service names only. A near miss on "restart" should ask, not restart.
    for word in set(re.findall(r"[a-z]{5,}", text)):
        near = difflib.get_close_matches(word, ("checkout", "payments", "database", "okafor"), 1, 0.8)
        if near and not find_services(word):
            text = re.sub(rf"\b{word}\b", near[0], text)
    # "Don't restart it" stops everything. "Web is not loading, please restart it" doesn't.
    anything = "|".join(p for v, p in INTENTS.items() if v != "log")
    for part in re.split(r"[,;.!?]", text):
        no = re.search(NO, part)
        if (no and re.search(rf"\b({INTENTS['second']})\b", part[:no.start()])
                and not re.search("|".join(rf"\b(?:{INTENTS[v]})\b" for v in RISKY), part[no.end():])):
            continue                          # "get a second call leader so I don't have to brief them"
        if re.search(rf"{NO}.*\b({anything})\b", part) or re.fullmatch(rf"\s*{NO}\s*", part):
            return None, "Leaving that alone. Nothing was done. Say just the thing you do want."

    risky = "|".join(INTENTS[v] for v in RISKY)
    asked_directly = re.search(REQUEST, text) and not re.search(r"\b(should|what if|did|already)\b", text)
    if re.search(rf"\b({risky})\b", text) and not asked_directly:
        request = re.split(REASON, spoken_to(text)[1])[0] or text
        blame = (re.search(r"\b(root cause|at fault|to blame)\b", text) and not text.endswith("?")
                 and not re.search(r"^(what|who|which|is|was)\b|\b(should|might|maybe|would)\b", text))
        if re.search(ASKING, request) and not blame:
            return None, "That's your call. If you want it done, ask for it, like \"Ines, please restart it\"."

    context = {"here": here, "log": log}
    clauses = [c.strip() for c in re.split(r"[,;.!]|\bthen\b|\band\b|&", text)]
    clauses = [c for c in clauses if c]
    commands, earlier, verb, to = [], None, None, None
    if len(clauses) > 1:                      # "... that change, Tomas"
        last, rest = spoken_to(clauses[-1])
        if last and not rest:
            to = last
            clauses.pop()
    line_to = to
    for clause in clauses:
        named, rest = spoken_to(clause)
        if named:
            to, line_to = named, line_to or named
            if not rest and len(clauses) > 1:
                continue
        if commands and intents(rest) == {"alarms"} and not text.endswith("?"):
            continue                          # "..., your alarm went red after it" is a reason, not a request
        got, reply = read_clause(rest, earlier, focus, verb, to, **context)
        if reply:
            # Polite lead-ins and split phrases often make sense read as one sentence.
            whole = read_clause(spoken_to(text)[1], None, focus, None, line_to, **context)
            return whole if whole[0] else (None, reply if len(clauses) == 1 else whole[1])
        verb = got[-1].split()[0]
        earlier = (got[-1].split() + [None])[1] if verb in NEEDS_SERVICE else earlier
        commands += [c for c in got if c not in commands or verb == "wait"]
    if len([c for c in commands if c.startswith("close")]) > 1:
        return None, "Only one service can be named at fault. Which one?"
    if "second" in commands:                  # the handoff includes the update
        commands = [c for c in commands if c != "update"]
    return (commands, None) if commands else (None, "Go ahead, I'm listening.")


class Game:
    def __init__(self, seed, out=print):
        self.rng = random.Random(seed)
        self.seed, self.out = seed, out
        self.fix, entry, self.clue, self.story = self.rng.choice(NIGHTS)
        self.log = sorted(self.rng.sample(DECOYS, 3) + ([entry] if entry else []))
        self.t = 0
        self.error = float(self.rng.randint(20, 30))
        self.lost = 0.0
        self.paged = {}       # service -> minute its owner arrives
        self.changes = []     # (minute made, verb, service)
        self.fixed_at = None
        self.restored_at = None   # minute errors reached zero
        self.last_update = 0
        self.due = UPDATE_EVERY   # minute the next update is expected by
        self.asks = 0         # times the vice president has asked
        self.asked_at = None
        self.late = False
        self.sev1 = False     # stays a Sev 1 once it has been one
        self.second = False   # a secondary call leader is briefing senior leaders
        manner = random.Random(f"leaders {seed}")
        self.pushy = manner.random() < PUSHY
        self.questions = manner.sample(UNHELPFUL, len(UNHELPFUL))
        self.over = False
        self.result = None
        self.focus = None     # last service mentioned, for "it"
        # Three of four go red: the cause, checkout, and casualties. Times are shuffled,
        # so first to fire proves nothing. Own dice, so old seeds keep their nights.
        dice = random.Random(f"alarms {seed}")
        red = list(dict.fromkeys([self.fix[1], "checkout"]))
        others = [s for s in SERVICES if s not in red]
        red += dice.sample(others, 3 - len(red))
        times = dice.sample(range(1, 13), 3)
        self.red = {s: f"02:{m:02d}" for s, m in zip(red, times)}
        self.seen = {}        # service -> what its graphs showed, and when

    def clock(self):
        m = 2 * 60 + 14 + self.t
        return f"{m // 60:02d}:{m % 60:02d}"

    def impact(self):
        """Minutes customers have been affected. Runs until errors reach zero, not until the fix is made."""
        return HEAD_START + (self.t if self.restored_at is None else self.restored_at)

    def impact_line(self):
        if self.restored_at is not None:
            return f"CUSTOMER IMPACT OVER after {self.impact()} min"
        return f"CUSTOMERS IMPACTED {self.impact()} min, since 01:53"

    def patience(self):
        """Leadership waits less the longer customers have been down."""
        if self.restored_at is not None:
            return UPDATE_EVERY
        if self.pushing():
            return SEV1_ASK
        return next((wait for limit, wait in PATIENCE if self.impact() < limit), 6)

    def pushing(self):
        """Senior leaders are on the bridge, asking things that don't help."""
        return self.sev1 and self.pushy and not self.second and self.restored_at is None

    def drag(self):
        """Extra minutes everything takes while leaders are waiting on you and talking."""
        return 0 if not self.late else 2 if self.pushing() else 1

    def numbers(self):
        state = ("errors at 0%" if self.restored_at is not None else
                 "error rate unclear" if len(self.settling()) > 1 else
                 f"{self.true_error():.0f}% of orders failing")
        return f"{self.impact()} minutes of customer impact, {state}."

    def check_sev1(self):
        if self.sev1 or self.fixed_at is not None:
            return
        if self.true_error() < SEV1_ERRORS and self.impact() < SEV1_IMPACT:
            return
        self.sev1 = True
        self.out(f"  {self.clock()}  This is now a Sev 1.")
        if self.second:
            self.out(f"         More senior leaders have questions. {SECOND} takes them, away from your bridge.")
        elif self.pushy:
            self.out("         Senior leaders join and start talking over the bridge. "
                     "Everything takes 2 minutes longer while they do.")
            self.late, self.due, self.asked_at = True, self.t, self.t - SEV1_ASK

    def executive(self):
        """Number first, one question, done. Never knows more than the bridge does."""
        if self.restored_at is not None:
            return f"Impact ended at {self.impact()} minutes. Why is this still open?"
        down = f"{self.impact()} minutes of customer impact."
        if len(self.settling()) > 1:
            return f"{down} {len(self.settling())} changes in flight and no clean error rate. Which one is the fix?"
        if self.pushing():
            return f"{down} {self.questions[self.asks % len(self.questions)]}"
        rate = self.true_error()
        if self.asks <= 1:
            return f"{down} {rate:.0f}% of orders failing. Where are we?"
        if self.asks == 2:
            return f"{down} {rate:.0f}% failing, {ORDERS * rate / 100:.0f} orders a minute. What's the fix, and when?"
        return f"{down} {self.lost:.0f} orders lost since 02:14. Who owns the fix? Give me a time."

    def alarms(self):
        busy = {c[2] for c in self.settling()}
        rows = []
        for s in SERVICES:
            if s in busy:
                state = "...  change in progress, alarm can't be trusted yet"
            elif s in self.red:
                state = f"RED  {ALARMS[s]}, since {self.red[s]}"
            else:
                state = "ok"
            rows.append(f"    {s:<10}{state}")
        return "\n".join(["  Alarms"] + rows)

    def menu(self):
        """Everything you can do right now, so nothing hides behind help."""
        def owner(s):
            state = "on the bridge" if self.here(s) else "on the way" if s in self.paged else "not paged"
            return f"{s} ({OWNERS[s]}, {state})"
        ready = [s for s in SERVICES if self.here(s)]
        names = " or ".join(OWNERS[s] for s in ready)
        asks = (f"{names} what they're seeing, or to roll back, restart or fail over their service" if ready
                else "nobody yet. Owners can explain, roll back, restart or fail over once they join")
        ago = self.t - self.last_update
        due = "OVERDUE" if self.late else f"next due in {max(0, self.due - self.t)} min"
        leaders = (f"{SECOND} is briefing them as secondary call leader" if self.second else
                   f"update them (last heard {ago} min ago, {due}) | assign {SECOND} as secondary call leader to brief them")
        return "\n".join([
            self.alarms(),
            f"  See     what changed tonight | graphs for {', '.join(SERVICES)}",
            f"  Page    {', '.join(owner(s) for s in SERVICES[:2])},",
            f"          {', '.join(owner(s) for s in SERVICES[2:])}",
            f"  Ask     {asks}",
            f"  Leaders {leaders}",
            f"  Also    wait | close, naming the service at fault",
        ] + ([f"  Seen    " + ", ".join(f"{s} {v}" for s, v in self.seen.items())] if self.seen else []))

    def settling(self):
        return [c for c in self.changes if self.t - c[0] < SETTLE]

    def here(self, service):
        return service in self.paged and self.paged[service] <= self.t

    def true_error(self):
        bump = 0
        for made, verb, service in self.settling():
            if (verb, service) != self.fix:
                bump += {"rollback": 3, "restart": 10, "failover": 15}[verb]
        return min(95.0, self.error + bump)

    def reading(self):
        """One change in flight reads cleanly. Each extra one adds fog."""
        extra = max(0, len(self.settling()) - 1)
        if extra:
            return f"somewhere under {min(99, int(self.true_error()) + 15 * extra)}%, too much moving to say"
        return f"{self.true_error():.0f}%"

    def tick(self, minutes=1):
        for _ in range(minutes):
            if self.over:
                return
            self.t += 1
            if self.fixed_at is None:
                for made, verb, service in self.changes:
                    if (verb, service) == self.fix and self.t - made >= SETTLE:
                        self.fixed_at = self.t
            if self.fixed_at is None:
                self.error = min(60.0, self.error + 0.5)
            else:
                self.error = 0.0 if self.error < 2 else self.error * 0.4
                if self.error == 0 and self.restored_at is None:
                    self.restored_at = self.t
                if self.red and self.error < 5:
                    self.red = {}
                    self.out(f"  {self.clock()}  The alarms clear.")
            for made, verb, service in self.changes:
                if self.t - made == SETTLE:
                    self.out(f"  {self.clock()}  {OWNERS[service]}: \"The {verb} on {service} is done. "
                             "How do errors look on your side?\"")
            self.lost += ORDERS * self.true_error() / 100
            for service, when in self.paged.items():
                if when == self.t:
                    self.out(f"  {self.clock()}  {OWNERS[service]} ({service}) joins the bridge: \"I'm here. What do you need?\"")
            self.check_sev1()
            again = SEV1_ASK if self.pushing() else ASK_AGAIN
            if not self.second and self.t >= self.due and (not self.late or self.t - self.asked_at >= again):
                self.asks += 1
                self.asked_at = self.t
                enters = ("A senior leader" if self.pushing() else
                          "The vice president" if self.asks > 1 else "A vice president joins")
                self.out(f"  {self.clock()}  {enters}: \"{self.executive()}\"")
                if not self.late:
                    self.late = True
                    self.out(f"         Everything takes {'2 minutes' if self.pushing() else 'a minute'} longer "
                             "until you send an update.")
            if self.t >= TIME_LIMIT:
                self.over, self.result = True, "timeout"
                self.out("  Day shift takes the bridge from you. It's still broken."
                         if self.fixed_at is None else
                         "  Day shift finds it fixed, and the incident still open.")

    def spend(self, minutes=1):
        self.tick(minutes + self.drag())

    def do(self, line):
        if not line.strip() or self.over:
            return
        commands, reply = understand(
            line, self.focus, [s for s in SERVICES if self.here(s)], self.log)
        if reply:
            self.out("  " + reply)
            return
        if len(commands) > 1:
            self.out("  (" + ", then ".join(commands) + ")")
        for command in commands:
            self.run(command)

    def run(self, line):
        words = line.lower().split()
        if not words or self.over:
            return
        verb, args = words[0], words[1:]
        target = args[0] if args else None
        if verb in ("help", "?"):
            self.out(HELP)
        elif verb == "quit":
            self.over, self.result = True, "quit"
        elif verb == "log":
            self.spend()
            self.out("  What changed tonight:")
            for entry in self.log:
                self.out("    " + entry)
        elif verb == "alarms":
            self.out(self.alarms())
        elif verb == "update":
            self.tick()
            self.last_update, self.late = self.t, False
            self.due = self.t + self.patience()
            if self.second:
                self.out(f"  You give {SECOND} the latest: \"{self.numbers()}\" They were already passing it on.")
            else:
                self.out(f"  You post: \"{self.numbers()} Next update in {self.due - self.t} minutes.\" "
                         + ("They'll be back. An update won't hold them for long on a Sev 1."
                            if self.pushing() else "Leadership goes quiet."))
        elif verb == "second":
            if self.second:
                self.out(f"  {SECOND} is already briefing senior leaders.")
                return
            self.second, self.late = True, False
            self.out(f"  You tell leadership once: \"{self.numbers()} {SECOND} is secondary call leader and will "
                     f"brief you from here.\"\n  {SECOND}: \"I have senior leaders. You run the bridge.\"")
            self.tick(HANDOFF)
            self.last_update = self.t
        elif verb == "wait":
            minutes = int(target) if target and target.isdigit() else 1
            self.tick(max(1, min(10, minutes)))
        elif verb in ("look", "page", "close") + VERBS:
            if target not in SERVICES:
                self.out(f"  {verb} what? One of: {', '.join(SERVICES)}")
                return
            self.focus = target
            getattr(self, "_" + verb, lambda s: self._change(verb, s))(target)
        else:
            self.out("  Nobody on the bridge knows what that means. Try: help")

    def _look(self, service):
        self.spend()
        if any(c[2] == service for c in self.settling()):
            self.out(f"  {service} is still settling from the last change. Nothing to read yet.")
        elif self.fixed_at is not None:
            self.out(f"  {service}: normal.")
        elif self.here(service):
            text = (self.clue if service == self.fix[1] else
                    CASUALTY.get(service, HEALTHY[service]) if service in self.red else HEALTHY[service])
            self.out(f"  {OWNERS[service]}: \"{text}\"")
        elif service == self.fix[1]:
            self.seen[service] = f"graphs wrong ({self.clock()})"
            self.out(f"  {service}: graphs look wrong since about 01:50. You'd need its owner to say why.")
        elif service == "checkout":
            self.seen[service] = f"errors, maybe not its own ({self.clock()})"
            self.out("  checkout: errors, but it's where every failure surfaces. Could be anyone's.")
        elif service in self.red:
            self.seen[service] = f"off, but only after errors began ({self.clock()})"
            self.out(f"  {service}: graphs went off after the first errors, not before. "
                     "Could be catching it from somewhere else.")
        else:
            self.seen[service] = f"graphs ordinary ({self.clock()})"
            self.out(f"  {service}: graphs look ordinary.")

    def _page(self, service):
        if service in self.paged:
            self.out(f"  {OWNERS[service]} is already " + ("here." if self.here(service) else "on the way."))
            return
        self.paged[service] = self.t + self.rng.randint(3, 6)
        self.out(f"  Paging {OWNERS[service]}.")
        self.spend()

    def _change(self, verb, service):
        if not self.here(service):
            self.out(f"  Only {OWNERS[service]} can do that, and they aren't on the bridge.")
            return
        self.changes.append((self.t, verb, service))
        mine = [e.split(": ", 1) for e in self.log if e.split()[1] == service + ":"]
        if verb != "rollback":
            doing = {"restart": f"Restarting {service} now.", "failover": f"Failing {service} over now."}[verb]
        elif mine:
            doing = f"On it, backing out the {mine[-1][0].split()[0]} one: {mine[-1][1]}."
        else:
            doing = f"Nothing of mine is in tonight's log, but I'll put {service} back a version."
        self.out(f"  {OWNERS[service]}: \"{doing} Give me {SETTLE} minutes.\"")
        self.spend()

    def _close(self, service):
        if self.error > 0 or self.settling():
            self.spend()
            self.out("  Not yet. Close it when errors read 0% and nothing is still settling.")
            return
        self.over = True
        self.result = "right" if service == self.fix[1] else "wrong"

    def summary(self):
        if self.result == "quit":
            return "  You hand over the bridge."
        wasted = sum((v, s) != self.fix for _, v, s in self.changes)
        lines = ["", f"  {self.story}",
                 f"  Customers impacted: {self.impact()} min" + (", and still counting" if self.restored_at is None else ""),
                 f"  Orders lost: {self.lost:.0f}   Minutes on the bridge: {self.t}   "
                 f"Changes that weren't the fix: {wasted}"]
        if self.result == "right":
            lines.append("  You named the right service. The postmortem will be short."
                         if wasted else
                         "  One change, one answer. Flat water.")
        elif self.result == "wrong":
            lines.append(f"  It's fixed, but you blamed the wrong service. It was {self.fix[1]}. "
                         "This one will come back.")
        lines.append(f"  Play this night again with --seed {self.seed}")
        lines.append(f"  Did it feel like a real bridge? Tell us: {FEEDBACK}")
        return "\n".join(lines)


HELP = f"""  Say it your own way, or use the short form:
  log                 what changed tonight
  alarms              which alarms are red (free, and always on screen)
  look SERVICE        read its graphs; says more once its owner is here
  page SERVICE        wake its owner (3 to 6 minutes to arrive)
  rollback SERVICE    \\
  restart SERVICE      > needs the owner, takes {SETTLE} minutes to show an effect
  failover SERVICE    /
  wait [MINUTES]      let the clock run
  update              tell leadership where things stand (1 minute, and they come back)
  second              tell them once, then {SECOND} briefs them as secondary call leader ({HANDOFF} minutes, and they don't)
  close SERVICE       end the incident and name the service at fault
  quit
  Services: {', '.join(SERVICES)}"""

INTRO = """
  02:14. Harbor Lane Tickets. Checkout is failing for some customers.
  You have the bridge. Nobody else is on it yet.
  Find the cause, fix it, then close it.

  Say what you want in plain sentences. Your options show at every prompt.
"""


CLEAR = "\033[H\033[J"   # cursor to the top left, then erase to the end


def rows(line, width):
    """Screen rows a line takes once the terminal wraps it. Color codes take none."""
    return max(1, -(-len(re.sub(r"\033\[[0-9;]*m", "", line)) // width))


def screen(board, talk, width, height):
    """The board once at the top, then as much recent conversation as fits above the prompt."""
    top = board.split("\n") + ["-" * min(width - 1, 78)]
    left = height - 1 - sum(rows(line, width) for line in top)
    said = [line for text in talk for line in text.split("\n")]
    newest = len(talk[-1].split("\n")) if talk else 0   # the latest reply always shows in full
    shown = []
    for i, line in enumerate(reversed(said)):
        left -= rows(line, width)
        if left < 0 and i >= newest:
            break
        shown.append(line)
    return "\n".join(top + shown[::-1])


def play(game, commands=None):
    if os.name == "nt":
        os.system("")   # turns on colors in the older Windows console
    color = sys.stdout.isatty()
    live = commands is None and color and sys.stdin.isatty() and os.environ.get("TERM") != "dumb"
    feed = iter(commands) if commands is not None else None
    talk = [INTRO.strip("\n")]
    if live:
        # Keep what was in the terminal: scroll it away instead of drawing over it.
        print("\n" * shutil.get_terminal_size().lines, end="")
    else:
        print(INTRO)
    while not game.over:
        impact = game.impact_line()
        menu = game.menu()
        if color:
            impact = f"\033[1;{31 if game.restored_at is None else 32}m{impact}\033[0m"
            menu = menu.replace("RED ", "\033[1;31mRED\033[0m ")
        board = f"[{game.clock()}] {'SEV 1 | ' if game.sev1 else ''}{impact} | errors {game.reading()}\n{menu}"
        if live:
            size = shutil.get_terminal_size()
            print(CLEAR + screen(board, talk, size.columns, size.lines))
        else:
            print("\n" + board)
        try:
            line = next(feed) if feed is not None else input("> ")
        except (StopIteration, EOFError, KeyboardInterrupt):
            print()
            game.result = "quit"
            break
        if feed is not None:
            print("> " + line)
        if live:
            reply = ["> " + line]
            game.out = reply.append
            game.do(line)
            talk.append("\n".join(reply))
        else:
            game.do(line)
    if live:
        print(CLEAR + "\n".join(talk))   # the whole conversation, to scroll back through
    print(game.summary())


def finish(game, service):
    while not game.over and (game.error > 0 or game.settling()):
        game.do("update" if game.late else "wait")
    game.do("close " + service)


def calm_bot(seed):
    """Looks first, pages one owner, makes one change. Reads only printed text."""
    said = []
    game = Game(seed, said.append)
    for service in SERVICES:
        game.do("look " + service)
        if "look wrong" in said[-1]:
            break
    game.do("page " + service)
    while not game.here(service):
        game.do("wait")
    game.do("look " + service)
    heard = " ".join(said)
    fix = next(n[0] for n in NIGHTS if n[2] in heard)
    game.do(" ".join(fix))
    finish(game, service)
    return game


def flail_bot(seed):
    """Pages everyone, then pulls a new lever every minute until errors drop."""
    game = Game(seed, lambda s: None)
    rng = random.Random(seed + 100000)
    for service in SERVICES:
        game.do("page " + service)
    levers = [(v, s) for v in VERBS for s in SERVICES]
    rng.shuffle(levers)
    while levers and game.fixed_at is None and not game.over:
        ready = [lever for lever in levers if game.here(lever[1])]
        if ready:
            levers.remove(ready[0])
            game.do(" ".join(ready[0]))
        else:
            game.do("wait")
    finish(game, game.changes[-1][2])   # credits the last thing it touched
    return game


def selftest(nights=600):
    failures = []

    def check(name, ok):
        print(("ok    " if ok else "FAIL  ") + name)
        if not ok:
            failures.append(name)

    calm = [calm_bot(s) for s in range(nights)]
    flail = [flail_bot(s) for s in range(nights)]
    check("every kind of night turns up", {g.fix for g in calm} == {n[0] for n in NIGHTS})
    check("calm bot closes every night with the right service", all(g.result == "right" for g in calm))
    check("calm bot makes exactly one change", all(len(g.changes) == 1 for g in calm))

    quiet = lambda s: None
    game = Game(1, quiet)
    game.do("rollback web")
    check("a change without its owner is refused", not game.changes)
    game.do("close " + game.fix[1])
    check("closing while it's broken is refused", not game.over)
    for _ in range(TIME_LIMIT):
        game.do("wait")
    check("doing nothing never fixes it", game.result == "timeout" and game.fixed_at is None)

    game = Game(1, quiet)
    verb, service = game.fix
    wrong = next(v for v in VERBS if v != verb)
    game.do("page " + service)
    game.do("wait 6")
    game.do(f"{wrong} {service}")
    game.do("wait 10")
    check("the wrong change doesn't fix it", game.fixed_at is None and len(game.changes) == 1)
    other = next(s for s in SERVICES if s != service)
    game.do(f"{verb} {service}")
    game.do("wait 10")
    game.do("wait 10")
    game.do("close " + other)
    check("blaming the wrong service is noticed", game.result == "wrong")

    heard = {
        "Please page the checkout team": ["page checkout"],
        "can you get the database owner on the bridge?": ["page db"],
        "page checkout and db": ["page checkout", "page db"],
        "page everyone": ["page " + s for s in SERVICES],
        "What changed tonight?": ["log"],
        "check the logs": ["log"],
        "check out the web graphs": ["look web"],
        "look and see what's wrong with payments": ["look payments"],
        "why is chekout failing?": ["look checkout"],
        "look at the db, then restart it": ["look db", "restart db"],
        "please roll the website back": ["rollback web"],
        "roll back the last deploy on web": ["rollback web"],
        "fail the card provider over": ["failover payments"],
        "wait five minutes": ["wait 5"],
        "tell the VP we're working on it": ["update"],
        "send a status update to leadership": ["update"],
        "the root cause is the database, close it": ["close db"],
        "Hi team, this is the IC, please page payments": ["page payments"],
        "what can I do": ["help"],
        "I want to talk to the web team": ["page web"],
        "let leadership know we are on it": ["update"],
    }
    for text, want in heard.items():
        got = understand(text)[0]
        check(f"hears: {text}" + ("" if got == want else f"   GOT {got}"), got == want)
    for text in ("don't restart the db", "don't page web and restart db", "should we restart the db?",
                 "did someone restart checkout?", "restart it", "restart db or web", "restart",
                 "restrat the db", "restart and check db", "we already restarted db", "close the incident",
                 "is db the root cause?", "is it the db at fault", "purple monkey", "checkout"):
        got = understand(text, focus="web")[0]
        check(f"asks:  {text}" + (f"   GOT {got}" if got else ""), not got)
    game = Game(1, quiet)
    game.do("page web")
    before = game.menu()
    game.do("wait 6")
    check("the menu tracks who is on the bridge",
          "Ines, on the way" in before and "Ines, on the bridge" in game.menu()
          and "Ines what they're seeing" in game.menu() and "nobody yet" in before)
    talk = {
        "Hey Tomas please rollback that change that seemsd to match when we saw errors": ["rollback checkout"],
        "Hey Tomas, can you roll back that change? It looks like it lines up with the errors": ["rollback checkout"],
        "tomas could you back that out": ["rollback checkout"],
        "Thomas, please undo your change, it might be the cause": ["rollback checkout"],
        "please roll back that change, Tomas": ["rollback checkout"],
        "checkout team, please revert your last deploy": ["rollback checkout"],
        "ask Tomas to roll back the change": ["rollback checkout"],
        "Tomas, customers are not able to pay, please roll back": ["rollback checkout"],
        "Tomas what are you seeing?": ["look checkout"],
        "hey tomas, do you see anything odd on your side": ["look checkout"],
        "Okafor can you restart it please": ["restart db"],
        "Okafor, would you fail it over to the replica": ["failover db"],
        "Tomas roll that back, then Okafor please restart the db": ["rollback checkout", "restart db"],
        "Tomas, can you join the bridge?": ["page checkout"],
        "Hey Ines can you hop on please": ["page web"],
        "Tomas can you page Wren": ["page payments"],
        "please roll back the 1:52 change": ["rollback checkout"],
        "Tomas, should we roll back?": None,
        "Tomas, please don't roll back": None,
        "Tomas can you restart web": None,
        "Tomas can you fix it": None,
        "thanks Tomas": None,
        "Ines please restart it": None,          # not on the bridge
        "roll that change back": None,           # two people it could mean
    }
    for text, want in talk.items():
        got = understand(text, None, ["checkout", "db"], ["01:52 checkout: x"])[0]
        check(f"talks: {text}" + ("" if got == want else f"   GOT {got}"), got == want)
    check("one person on the bridge is who you mean",
          understand("please roll that change back", None, ["checkout"])[0] == ["rollback checkout"])
    for text, want in {"what alarms are going off?": ["alarms"], "show me the alerts": ["alarms"],
                       "check the db alarm": ["look db"], "Tomas why is your alarm red?": ["look checkout"],
                       "Tomas please roll back that change, your alarm went red after it": ["rollback checkout"],
                       }.items():
        got = understand(text, None, ["checkout"])[0]
        check(f"alarm: {text}" + ("" if got == want else f"   GOT {got}"), got == want)
    boards = [Game(s, quiet) for s in range(nights)]
    check("three alarms are red, always including the cause and checkout",
          all(len(g.red) == 3 and g.fix[1] in g.red and "checkout" in g.red for g in boards))
    first = sum(min(g.red, key=g.red.get) == g.fix[1] for g in boards) / nights
    check(f"first alarm to fire is the cause only about a third of the time ({first:.0%})", 0.27 < first < 0.40)
    check("alarms clear once it's fixed", all(not g.red for g in calm))
    game = Game(1, quiet)
    game.do("wait 10")
    check("alarms stay red until it's fixed", len(game.red) == 3)

    game = Game(1, quiet)
    game.do("purple monkey")
    check("not being understood costs no time", game.t == 0)
    game.do("please look at the web graphs")
    check("a sentence plays the same as its short form", game.t == 1 and game.focus == "web")

    game = Game(1, quiet)
    start = game.impact()
    game.do("wait 5")
    check("the impact clock starts at 21 minutes and runs with the game", (start, game.impact()) == (21, 26))
    verb, service = game.fix
    game.do("page " + service)
    game.do("wait 6")
    game.do(f"{verb} {service}")
    while game.fixed_at is None:
        game.do("wait")
    check("the impact clock keeps running after the fix, while errors drain",
          game.error > 0 and game.restored_at is None)
    while game.error > 0:
        game.do("wait")
    stopped = game.impact()
    game.do("wait 5")
    check("the impact clock stops when errors reach zero", game.impact() == stopped == 21 + game.t - 5)

    said = []
    game = Game(1, said.append)
    game.pushy = False
    vp = lambda: [x for x in said if "vice president" in x]
    game.do("wait 10"), game.do("wait 1")
    check("no executive before an update is due", not vp())
    game.do("wait 1")
    check("the vice president joins with the impact minutes and error rate",
          len(vp()) == 1 and f"33 minutes of customer impact. {game.true_error():.0f}% of orders" in vp()[0])
    game.do("wait 5")
    check("ignored, they ask again in 5 minutes with a sharper question", len(vp()) == 2 and "38 minutes" in vp()[1]
          and "orders a minute" in vp()[1])
    game.do("update")
    check("an update quiets them and promises the next one", not game.late and "39 minutes" in said[-1]
          and "Next update in 12 minutes" in said[-1])
    game.do("wait 10")
    game.do("update")
    check("patience shrinks as impact climbs", len(vp()) == 2 and "Next update in 9 minutes" in said[-1])
    game.do("wait 8")
    early = len(vp())
    game.do("wait 1")
    check("they come back when that promise is missed", (early, len(vp())) == (2, 3) and "Give me a time" in vp()[-1])
    game.do("update")
    check("past an hour they want one every 6 minutes", "Next update in 6 minutes" in said[-1])
    game.changes = [(game.t, "restart", "web"), (game.t, "restart", "db")]
    check("the vice president can't quote a rate the bridge can't read",
          "no clean error rate" in game.executive() and "%" not in game.executive())

    for text in ("assign a secondary call leader to disseminate information to senior leaders",
                 "assign a secondary call leader to update senior leaders", "page the secondary call leader",
                 "Sana, can you keep leadership updated?", "Sana please brief the executives",
                 "get a second IC on here for the execs", "have someone brief the leaders",
                 "send leadership one update and assign a second call leader to handle them",
                 "I need a secondary call leader so I don't have to talk to the VP", "get leadership off the bridge",
                 "can someone else handle leadership?", "second"):
        got = understand(text, None, ["db"])[0]
        check(f"second: {text}" + ("" if got == ["second"] else f"   GOT {got}"), got == ["second"])
    for text in ("don't assign a secondary call leader", "should we get a second call leader?",
                 "who is the secondary call leader?", "assign a secondary call leader and don't restart the db"):
        got = understand(text)[0]
        check(f"not yet: {text}" + (f"   GOT {got}" if got else ""), not got)

    def sev1_night(seed, pushy=True):
        said.clear()
        game = Game(seed, said.append)
        game.pushy, game.error = pushy, 39.0
        game.do("wait 2")
        return game

    game = sev1_night(1)
    check("40% failing makes it a Sev 1 and leaders pile in", game.sev1 and game.late and game.drag() == 2
          and any(q in " ".join(said) for q in UNHELPFUL))
    game.do("update")
    quiet_now = not game.late
    game.do("wait 3")
    check("on a Sev 1 an update only holds them 3 minutes", quiet_now and game.late)
    game.do("second")
    said.clear()
    game.do("wait 10"), game.do("wait 10")
    check("a secondary call leader keeps them off the bridge for good",
          game.drag() == 0 and not any("leader" in x or "vice president" in x for x in said))
    game = sev1_night(1, pushy=False)
    check("some nights senior leaders behave", game.sev1 and not game.late and game.drag() == 0)
    game = Game(1, said.append)
    game.do("second")
    game.error = 45.0
    game.do("wait 1")
    check("one assigned early holds when it becomes a Sev 1", game.sev1 and not game.late)
    talk = [f"> say {i}\n  reply {i}" for i in range(30)]
    drawn = screen("BOARD\n  Alarms", talk, 80, 24)
    check("the board draws once, with the newest reply under it, and fits the window",
          drawn.count("BOARD") == 1 and drawn.endswith("reply 29") and len(drawn.split("\n")) == 23)
    check("a reply longer than the window still shows in full",
          "line 0\n" in screen("BOARD", talk + ["\n".join(f"line {i}" for i in range(40))], 80, 24))
    check("wrapped lines count as the rows they take, color codes as none",
          rows("x" * 81, 80) == 2 and rows("\033[1;31m" + "x" * 80 + "\033[0m", 80) == 1 and rows("", 80) == 1)
    check("leaders are pushy on most nights, not all", 0.68 < sum(g.pushy for g in boards) / nights < 0.82)

    def work(seed, handle):
        """The calm bot's moves on a Sev 1, with one way of handling leaders."""
        game = sev1_night(seed)
        verb, service = game.fix
        if handle == "second":
            game.do("second")
        for step in [f"look {x}" for x in SERVICES] + ["log", f"page {service}"]:
            if handle == "update" and game.late:
                game.do("update")
            game.do(step)
        while not game.here(service):
            game.do("wait")
        game.do(f"look {service}"), game.do(f"{verb} {service}")
        while game.fixed_at is None and not game.over:
            game.do("wait")
        return game.lost
    lost = {how: statistics.median(work(s, how) for s in range(200)) for how in ("second", "update", "ignore")}
    check("on a Sev 1 a secondary call leader beats updating, and updating beats ignoring them ("
          + ", ".join(f"{k} {v:.0f}" for k, v in lost.items()) + " orders lost)",
          lost["second"] < lost["update"] < lost["ignore"])
    print(f"Sev 1 reached: calm {sum(g.sev1 for g in calm) / nights:.0%}, flail {sum(g.sev1 for g in flail) / nights:.0%}")

    def report(name, games):
        print(f"{name}: median orders lost {statistics.median(g.lost for g in games):.0f}, "
              f"median minutes {statistics.median(g.t for g in games):.0f}, "
              f"right service named {sum(g.result == 'right' for g in games) / len(games):.0%}")

    print(f"\n{nights} nights each")
    report("calm ", calm)
    report("flail", flail)
    wins = sum(c.lost < f.lost for c, f in zip(calm, flail))
    print(f"calm lost fewer orders on {wins / nights:.0%} of nights")
    return 1 if failures else 0


def main():
    parser = argparse.ArgumentParser(description="A small incident-command game.")
    parser.add_argument("--seed", type=int, help="play a particular night again")
    parser.add_argument("--script", help="commands separated by commas")
    parser.add_argument("--selftest", action="store_true", help="check the rules and compare two bots")
    parser.add_argument("--version", action="version", version=f"incident-bridge-game {__version__}")
    args = parser.parse_args()
    if args.selftest:
        return selftest()
    seed = args.seed if args.seed is not None else random.randrange(10000)
    commands = [c.strip() for c in args.script.split(",")] if args.script else None
    play(Game(seed), commands)
    return 0


if __name__ == "__main__":
    sys.exit(main())
