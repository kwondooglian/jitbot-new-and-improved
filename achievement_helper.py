# Achievements: battle.py records what happens in every battle (battleInfo[...]["track"], newTrack below), and when the battle
# ends main.py asks award() to check every achievement in achievementList (utils.py) the player doesn't have yet. The new ones
# give their reward right away. pages() builds the /achievements pages.
import datetime
from collections import Counter
from utils import achievementList, achievementEmblems, rChar, srChar, ssrChar, specialChar, enemyGroups

ACHIEVEMENTS = {achievement["id"]: achievement for achievement in achievementList}


def _battle():
    import battle  # battle.py imports this file too, so it is only imported here once a battle is running
    return battle


def rarityOf(char):
    return "R" if char in rChar else "SR" if char in srChar else "SSR" if char in ssrChar + specialChar else "other"


def baseName(char):
    return char.split("_", 1)[-1].rstrip("0123456789")  # "r_max" -> "max"


# ============================================================================
# DURING A BATTLE (battle.py calls these)
# ============================================================================

def newTrack():
    """What battle.py records for 1 battle. moves = every move (players and enemies, with what it hit, missed and knocked out),
    deaths = every team member that went down and what did it, dot = Burn / Bleed damage, the rest is for single achievements."""
    return {"moves": [], "deaths": [], "dot": {}, "riposteTaken": 0, "rewound": set(), "flags": set(),
            "premonitions": [], "lastWords": [], "enemyBlast": False, "absorbed": []}


def kindOf(discordID, side, unit):
    """The enemy a unit really is: Ruffian1 -> Ruffian, Released Agent -> Agent."""
    return _battle().battleStats[discordID][side][unit].get('kind') or unit.rstrip("0123456789")


def checkMoment(discordID):
    """After every move and at the end of every round: the achievements about how things are right at that moment."""
    b = _battle()
    if not b.battleExists(discordID):
        return
    flags = b.battleInfo[discordID]['track']['flags']
    players = b.aliveUnits(discordID, 'players')
    bleeding = lambda side, unit: any(effect['kind'] == 'dot' and effect['name'] == "Bleed" for effect in b.getEffects(discordID, side, unit))
    for enemy in b.aliveUnits(discordID, 'enemies'):
        kind = kindOf(discordID, 'enemies', enemy)
        if kind == "Ruffian" and b.debuffCount(discordID, 'enemies', enemy) >= 5:
            flags.add("make_a_wish")
        if kind == "Agent" and any(effect['kind'] == 'debuff' and effect['stats'].get('EE', 0) < 0 for effect in b.getEffects(discordID, 'enemies', enemy)):
            flags.add("no_fair")
        if kind == "Jack Noir" and players and bleeding('enemies', enemy) and all(bleeding('players', unit) for unit in players):
            flags.add("paint_red")
        if kind == "Hegemonic Brute" and any(b.attackStat(discordID, 'players', unit) > b.attackStat(discordID, 'enemies', enemy) for unit in players):
            flags.add("mangrit")


def snapshot(discordID):
    """Everything the checks need from a battle, taken before battle.py throws the battle away (None if there is no battle)."""
    b = _battle()
    if not b.battleExists(discordID) or 'track' not in b.battleInfo[discordID]:
        return None
    info, stats = b.battleInfo[discordID], b.battleStats[discordID]
    state = info.get('item')
    return {"fight": info.get('fight'), "team": list(info.get('team', [])), "round": info['round'], "track": info['track'],
            "item": state["data"]["name"] if state else None, "stolen": info['stolenGrist'],
            "kinds": {unit: kindOf(discordID, 'enemies', unit) for unit in stats['enemies']},
            "maxHP": {unit: b.maxHP(discordID, 'enemies', unit) for unit in stats['enemies']},
            "basic": {unit: next(iter(b.allAbilities[discordID]['players'][unit]), None) for unit in stats['players']}}


# ============================================================================
# THE CHECKS (1 per achievement id, True = the battle that just ended earned it)
# ============================================================================

class Ended:
    """1 battle that just ended, with the questions the checks ask about it."""

    def __init__(self, shot, ending, dropped, progress):
        self.__dict__.update(shot)
        self.won, self.lost = ending == "victory", ending == "defeat"
        self.dropped, self.progress, self.flags = dropped, progress, shot["track"]["flags"]
        self.moves = shot["track"]["moves"]
        self.teamMoves = [move for move in self.moves if move["side"] == "players"]       # counter attacks too
        self.chosenMoves = [move for move in self.teamMoves if not move["counter"]]       # the ones the player picked

    def kind(self, unit):
        return self.kinds.get(unit, unit)

    def teamIs(self, size, rarity):
        return len(self.team) == size and all(rarityOf(char) == rarity for char in self.team)

    def allRarity(self, rarity):
        return bool(self.team) and all(rarityOf(char) == rarity for char in self.team)

    def onlyMoves(self, allowed):
        """Every move the player picked (Skip doesn't count) is an allowed one, and there was at least 1."""
        picked = [move for move in self.chosenMoves if move["ability"] != "Skip"]
        return bool(picked) and all(allowed(move) for move in picked)

    def isBasic(self, move):
        return move["ability"] == self.basic.get(move["actor"])

    def enemyMoves(self, kind, ability=None):
        return [move for move in self.moves if move["side"] == "enemies" and self.kind(move["actor"]) == kind
                and ability in (None, move["ability"])]

    def kills(self, kind):
        """(the team's move, the enemy unit, the names of what was on it right before) for every time the team knocked out that enemy."""
        return [(move, target, before) for move in self.teamMoves for target, before in move.get("kills", []) if self.kind(target) == kind]

    def damageOn(self, move, unit):
        return max((damage for target, damage in move.get("landed", []) if target == unit), default=0)

    def lastDeaths(self):
        """What knocked out each team member (the last time, Rewind can bring them back): {unit: (side, actor, move name) or text}."""
        return {death["unit"]: death["cause"] for death in self.track["deaths"]}

    def causedBy(self, cause, kind, ability):
        return isinstance(cause, tuple) and len(cause) == 3 and cause[0] == "enemies" and self.kind(cause[1]) == kind and cause[2] == ability

    def roundsOfRolls(self, kind):
        """{round: (hits that landed, attacks that missed)} for every round the enemy attacked."""
        rounds = {}
        for move in self.enemyMoves(kind):
            landed, missed = rounds.get(move["round"], (0, 0))
            rounds[move["round"]] = (landed + len(move.get("landed", [])), missed + len(move.get("missed", [])))
        return {round_: rolls for round_, rolls in rounds.items() if sum(rolls)}

    def dodgeStreak(self, kind):
        """The most rounds in a row the enemy attacked and nothing landed (rounds it didn't attack don't count either way)."""
        best = streak = 0
        for round_, (landed, missed) in sorted(self.roundsOfRolls(kind).items()):
            streak = 0 if landed else streak + 1
            best = max(best, streak)
        return best

    def staringContest(self):
        byRound = {}
        for move in self.chosenMoves:
            byRound.setdefault(move["round"], []).append(move)
        return any(all(move["ability"] == "Skip" and "Riposte" in move["foeEffects"] for move in moves) and len(moves) >= moves[0]["teamAlive"]
                   for moves in byRound.values())

    def lastMoveBeforeKill(self, kind):
        killed = next((n for n, move in enumerate(self.moves) if move["side"] == "players"
                       and any(self.kind(target) == kind for target, _ in move.get("kills", []))), None)
        if killed is None:
            return None
        before = [move for move in self.moves[:killed] if move["side"] == "enemies" and self.kind(move["actor"]) == kind]
        return before[-1]["ability"] if before else None

    def canonDeath(self):
        for move, unit, _ in self.kills("Draconian Dignitary"):
            dealt = sum(damage for other in self.teamMoves if other["round"] == move["round"] for target, damage in other.get("landed", []) if target == unit)
            if dealt > self.maxHP.get(unit, 0) * 0.75:
                return True
        return False

    def happyDance(self):
        scampers = 0
        for move in self.moves:
            if move["side"] == "enemies" and self.kind(move["actor"]) == "Courtyard Droll":
                scampers = scampers + 1 if move["ability"] == "Scamper" else 0
            elif move["side"] == "players" and scampers >= 2 and any(self.kind(target) == "Courtyard Droll" for target, _ in move.get("landed", [])):
                return True
        return False

    def daveSavedEveryone(self):
        # Dave can't rewind himself, so it is all the other Heroes he fights with
        heroes = {unit for unit, kind in self.kinds.items() if kind in enemyGroups.get("Heroes of Legend", {}).get("enemies", []) and kind != "Dave"}
        return bool(heroes) and heroes <= self.track["rewound"]


def goal(achievementId):
    return ACHIEVEMENTS[achievementId].get("goal", 1)


CHECKS = {
    # Ruffian
    "slap_fight": lambda c: c.fight == "Ruffian" and c.won and c.teamIs(1, "R") and c.onlyMoves(c.isBasic),
    "overkill": lambda c: c.fight == "Ruffian" and any(damage >= 1000 for move in c.teamMoves for target, damage in move.get("landed", []) if c.kind(target) == "Ruffian"),
    "are_you_fr": lambda c: c.fight == "Ruffian" and c.teamIs(4, "SSR"),
    "make_a_wish": lambda c: c.fight == "Ruffian" and "make_a_wish" in c.flags,
    "speedblitz": lambda c: c.fight == "Ruffian" and c.won and not any(move["side"] == "enemies" for move in c.moves),
    "lie_down": lambda c: c.fight == "Ruffian" and c.lost,
    # Agent
    "ultra_instinct": lambda c: c.fight == "Agent" and c.dodgeStreak("Agent") >= 5,
    "missed_me": lambda c: c.fight == "Agent" and any(check == 2 and would >= 200 for move in c.teamMoves
                                                       for target, check, would in move.get("missed", []) if c.kind(target) == "Agent"),
    "no_fair": lambda c: c.fight == "Agent" and "no_fair" in c.flags,
    "fairs": lambda c: c.fight == "Agent" and c.won and c.item == "Agent Knife",
    "citizens_arrest": lambda c: c.fight == "Agent" and c.won and c.teamIs(4, "R"),
    # Spearman
    "frotting": lambda c: c.fight == "Spearman" and c.won and c.item == "Dersite Longman's Spear" and len(c.team) >= 3
                          and any(move["actor"] == c.team[2] for move, _, _ in c.kills("Spearman")),
    "duck": lambda c: c.fight == "Spearman" and any(move.get("missed") and not move.get("landed") and len(move["missed"]) >= len(move.get("targets", []))
                                                    for move in c.enemyMoves("Spearman", "Swipe")),
    "tameshigiri": lambda c: c.fight == "Spearman" and c.lost and set(c.lastDeaths()) >= set(c.team)
                             and all(c.causedBy(cause, "Spearman", "Swipe") for cause in c.lastDeaths().values()),
    "spear_ranged": lambda c: c.fight == "Spearman" and any(move["params"].get("ranged") for move, _, _ in c.kills("Spearman")),
    "decimation": lambda c: c.progress.get("spearman_wins", 0) >= goal("decimation"),
    # Grunt
    "blow_for_blow": lambda c: c.fight == "Grunt" and c.won and len(c.team) == 1 and c.onlyMoves(lambda move: move["ability"] == "Punch"),
    "bigger_they_are": lambda c: c.fight == "Grunt" and c.won and not any(move.get("missed") for move in c.teamMoves),
    "bloodletting": lambda c: c.fight == "Grunt" and sum(damage for (side, unit, name), damage in c.track["dot"].items()
                                                         if side == "enemies" and name == "Bleed" and c.kind(unit) == "Grunt") >= 125,
    "whack_a_mole": lambda c: c.fight == "Grunt" and any(len(move.get("targets", [])) == 4 and len(move.get("landed", [])) == 1 and len(move.get("missed", [])) == 3
                                                         for move in c.enemyMoves("Grunt", "Slam")),
    "davids_goliath": lambda c: c.fight == "Grunt" and c.won and c.item is None and c.teamIs(2, "R"),
    # Teniente
    "fancy_duel": lambda c: c.fight == "Teniente" and c.won and c.item is None and len(c.team) == 1
                            and any({"Code of Honour", "Dueling"} & before for _, _, before in c.kills("Teniente")),
    "flesh_wound": lambda c: c.fight == "Teniente" and c.track["riposteTaken"] >= 500,
    "staring_contest": lambda c: c.fight == "Teniente" and c.staringContest(),
    "right_here_bra": lambda c: c.fight == "Teniente" and any("L" in move["letters"] and "Code of Honour" in move["actorEffects"] for move in c.chosenMoves),
    "last_laugh": lambda c: c.fight == "Teniente" and any("Riposte" in before and c.damageOn(move, unit) >= 500 for move, unit, before in c.kills("Teniente")),
    # Conquistador
    "all_bark": lambda c: c.fight == "Conquistador" and c.won and c.lastMoveBeforeKill("Conquistador") == "Battle Cry",
    "spanish_gold": lambda c: c.fight == "Conquistador" and "Stolen Grist Cache" in c.dropped,
    "colonized": lambda c: c.fight == "Conquistador" and not c.won and c.stolen >= 40,
    "close_call": lambda c: c.fight == "Conquistador" and c.won and c.stolen >= 30,
    # Jack Noir
    "free_eats": lambda c: c.fight == "Jack Noir" and c.item == "Milk Bottle",
    "paint_red": lambda c: c.fight == "Jack Noir" and "paint_red" in c.flags,
    "trophy_binge": lambda c: c.fight == "Jack Noir" and "Knife Noir" in c.dropped,
    "sovereign_slayer": lambda c: c.fight == "Jack Noir" and c.lost and c.teamIs(4, "SSR"),
    "not_a_pleasure": lambda c: c.progress.get("jack_day_wins", 0) >= goal("not_a_pleasure"),
    # Draconian Dignitary ("ascend" has no check: nobody can get it until it has a condition)
    "canon_death": lambda c: c.fight == "Draconian Dignitary" and c.canonDeath(),
    "moirail": lambda c: c.fight == "Draconian Dignitary" and c.won and c.item == "Knife Noir",
    "prized_troubleshooter": lambda c: c.fight == "Draconian Dignitary" and c.lost and c.round <= 5 and bool(c.team)
                                       and not any(rarityOf(char) == "R" for char in c.team),
    "closeted_furry": lambda c: c.fight == "Draconian Dignitary" and c.won and c.item == "Bag of Purina Treats",
    # Hegemonic Brute
    "passionate": lambda c: c.fight == "Hegemonic Brute" and c.won and c.onlyMoves(
        lambda move: c.isBasic(move) or ("D" in move["letters"] and not {"A", "B", "F"} & set(move["letters"]))),
    "mangrit": lambda c: c.fight == "Hegemonic Brute" and "mangrit" in c.flags,
    "surprisingly_sneaky": lambda c: c.fight == "Hegemonic Brute" and max(Counter(
        move["round"] for move in c.teamMoves for target, check, _ in move.get("missed", []) if check == 2 and c.kind(target) == "Hegemonic Brute").values(), default=0) >= 3,
    "headless": lambda c: c.fight == "Hegemonic Brute" and any(not landed for landed, missed in c.roundsOfRolls("Hegemonic Brute").values()),
    "heavy_lifter": lambda c: c.fight == "Hegemonic Brute" and any(baseName(move["actor"]) == "max" for move, _, _ in c.kills("Hegemonic Brute")),
    # Courtyard Droll
    "insult_injury": lambda c: c.fight == "Courtyard Droll" and c.lost and bool(c.track["deaths"])
                               and c.causedBy(c.track["deaths"][-1]["cause"], "Courtyard Droll", "Bull Penis Cane"),
    "seal_approval": lambda c: c.fight == "Courtyard Droll" and c.won and c.allRarity("R"),
    "expert_defuser": lambda c: c.fight == "Courtyard Droll" and c.won and not c.track["enemyBlast"],
    "happy_dance": lambda c: c.fight == "Courtyard Droll" and c.happyDance(),
    "unnecessary_force": lambda c: c.fight == "Courtyard Droll" and any(c.kind(unit) == "Courtyard Droll" for unit in c.track["absorbed"]),
    # Heroes of Legend
    "hero_of_legend": lambda c: c.fight == "Heroes of Legend" and any(not move.get("kills") for move in c.enemyMoves("John", "Windy Thing")),
    "time_travel": lambda c: c.fight == "Heroes of Legend" and c.daveSavedEveryone(),
    "knew_youd_say": lambda c: c.fight == "Heroes of Legend" and any(
        not any(death["round"] == round_ for death in c.track["deaths"]) and (round_ < c.round or c.won) for round_ in c.track["premonitions"]),
    "doggy_girl": lambda c: c.fight == "Heroes of Legend" and any(survived for unit, survived in c.track["lastWords"] if c.kind(unit) == "Jade"),
    "beyond_canon": lambda c: c.fight == "Heroes of Legend" and c.won,
}


# ============================================================================
# AFTER A BATTLE (main.py calls this) + /achievements
# ============================================================================

def rewardText(reward, items=None):
    """Like "10 Boondollars + Battle Worn Spear (item) + Heavy Lifter emblem" ("" = no reward)."""
    parts = []
    if reward.get("boondollars"):
        parts.append(f"{reward['boondollars']} Boondollar{'' if reward['boondollars'] == 1 else 's'}")
    if reward.get("grist"):
        parts.append(f"{reward['grist']} Grist")
    if reward.get("item"):
        parts.append(f"{reward['item']} (item)")
    if reward.get("emblem"):
        parts.append(f"{achievementEmblems.get(reward['emblem'], {}).get('name', reward['emblem'])} emblem")
    return " + ".join(parts)


def award(collection, userID, shot, ending, dropped=()):
    """Checks the achievements the player doesn't have yet against the battle that just ended, gives the new ones and their rewards.
    Returns the text for the battle embed ("" if nothing new). Errors in a check only skip that check."""
    if shot is None or ending == "error":
        return ""
    user = collection.find_one({"user_id": userID}) or {}
    progress = dict(user.get("achievement_progress") or {})
    # the achievements that take many battles count their wins here
    if ending == "victory" and shot["fight"] == "Spearman":
        progress["spearman_wins"] = progress.get("spearman_wins", 0) + 1
    if ending == "victory" and shot["fight"] == "Jack Noir":
        today = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")
        if progress.get("jack_day") != today:
            progress["jack_day"], progress["jack_day_wins"] = today, 0
        progress["jack_day_wins"] += 1
    if progress != (user.get("achievement_progress") or {}):
        collection.update_one({"user_id": userID}, {"$set": {"achievement_progress": progress}})

    ended = Ended(shot, ending, list(dropped), progress)
    have = set(user.get("achievements") or [])
    earned = []
    for achievement in achievementList:
        check = CHECKS.get(achievement["id"])
        if achievement["id"] in have or not check:
            continue
        try:
            if check(ended):
                earned.append(achievement)
        except Exception as error:  # a broken check shouldn't stop the battle from ending
            print(f"[ACHIEVEMENT WARNING] The check of {achievement['id']} broke ({error!r}), so it was skipped this time")
    if not earned:
        return ""

    text = ""
    owned = set(user.get("items") or [])
    for achievement in earned:
        reward = achievement["reward"]
        update = {"$addToSet": {"achievements": achievement["id"]}}
        gains = {key: reward[key] for key in ("boondollars", "grist") if reward.get(key)}
        if gains:
            update["$inc"] = gains
        if reward.get("emblem"):
            update["$addToSet"]["emblems"] = reward["emblem"]
        collection.update_one({"user_id": userID}, update)
        got = rewardText(reward)
        # items: 1 of each, like item drops
        if reward.get("item") and reward["item"] in owned:
            got = got.replace(f"{reward['item']} (item)", f"{reward['item']} (you already have it)")
        elif reward.get("item"):
            collection.update_one({"user_id": userID, "items": {"$ne": reward["item"]}}, {"$push": {"items": reward["item"]}})
            owned.add(reward["item"])
        text += f"\n🏆 **Achievement unlocked: {achievement['name']}**" + (f" ({got})" if got else "")
    return text


def progressText(achievement, user):
    """Like " (12/1000)" for the ones that take many battles, "" for the rest."""
    progress = user.get("achievement_progress") or {}
    if achievement["id"] == "decimation":
        return f" ({progress.get('spearman_wins', 0)}/{goal('decimation')})"
    if achievement["id"] == "not_a_pleasure":
        today = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")
        wins = progress.get("jack_day_wins", 0) if progress.get("jack_day") == today else 0
        return f" ({wins}/{goal('not_a_pleasure')} today)"
    return ""


def pages(user):
    """The /achievements pages: 1 page per section (1 enemy and its achievements), in the order of achievementList."""
    have = set(user.get("achievements") or [])
    sections = {}
    for achievement in achievementList:
        done = achievement["id"] in have
        reward = rewardText(achievement["reward"])
        sections.setdefault(achievement["section"], []).append(
            f"{'✅' if done else '⬜'} **{achievement['name']}**{'' if done else progressText(achievement, user)}\n"
            f"{achievement['condition'] or '???'}" + (f"\n*Reward: {reward}*" if reward else ""))
    return [f"__**{section}**__\n" + "\n\n".join(blocks) for section, blocks in sections.items()]
