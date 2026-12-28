# Incident Bridge Game

On a real incident bridge, the pressure comes from the clock: how long have
customers been hurting, and who's about to ask you about it? This is a small
terminal game about that. A round takes about five minutes.

**This is an early version, and I want to keep improving it.** If you've run bridges,
[tell me what felt real and what's missing](https://github.com/brackettmj/incident-bridge-game/issues/new/choose).
Your feedback will shape what gets added next.

It's 02:14. Checkout is failing for some customers, and three alarms are red.
You have the bridge. Find the cause, get it fixed, then close it.

```
  02:50  A senior leader: "57 minutes of customer impact. Can we get more people on this call?"

[02:51] SEV 1 | CUSTOMERS IMPACTED 58 min, since 01:53 | errors 40%
> assign a secondary call leader to brief senior leaders
  Sana: "I have senior leaders. You run the bridge."
> Tomas, please roll back that change that matches when we saw errors
  Tomas: "On it, backing out the 01:52 one: config only, retry limit 3 -> 30. Give me 4 minutes."
```

## Play

You need Python 3.9 or newer, and nothing else.

```
git clone https://github.com/brackettmj/incident-bridge-game
cd incident-bridge-game
python3 bridge.py
```

On Windows, the last line is `py bridge.py`. No git? Use **Code > Download ZIP** on
the GitHub page, unzip it, and run the same command in that folder.

If you have [uv](https://docs.astral.sh/uv/), one line does it all:

```
uvx --from git+https://github.com/brackettmj/incident-bridge-game incident-bridge
```

## How it works

- **Type what you'd say.** "Tomas, can you join the bridge?" and "what changed tonight?" both
  work. Your options show at every prompt.
- **Alarms tell you where to look**, not which service is the cause.
- **Changes take 4 minutes to show an effect.** Make several at once and you can't
  tell what the error rate is doing.
- **Leadership wants updates**, and waits less as customer impact climbs. If it becomes a
  Sev 1, they usually get louder.
- **Every night has a seed.** Send it to a colleague and compare how you each handled it.

There's no AI in the game and it makes no network connections. The company, people and
incidents are made up.

## Feedback

Have you run bridges? I'd like to know what felt real, what didn't, and what's missing.
[Tell me here.](https://github.com/brackettmj/incident-bridge-game/issues/new/choose)
If it misunderstood something you typed, send the exact sentence and I'll add it to the tests.
Issues are public, so please leave out company names and real incident details.

## Working on it

Everything is in `bridge.py`. `python3 bridge.py --selftest` checks the rules and the
language, then plays 600 nights with a calm bot and a flailing one.

Built with Claude. MIT licensed.
