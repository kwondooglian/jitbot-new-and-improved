import copy
import random
# what some enemies' passives use: if utils.py doesn't have one of these (an older copy of it got saved over a newer one),
# battles still work without that passive and the console says what is missing
enemySummons, enemyLoot, enemyBlasts, enemyForesight, enemyPremonitions, enemyRewinds, enemyChipRewinds, enemyNegates, enemyLastWords, characterPassives, enemyStatsShown, enemyDeathBeams, ultimateWeaponOff, enemyPacks, enemyRaisers, enemyEvasionFollows, enemyImmunities, enemyTickResist = {}, {}, {}, [], {}, {}, {}, {}, {}, {}, [], {}, [], {}, {}, {}, {}, {}
from utils import *
import utils
for setting in ("enemySummons", "enemyLoot", "enemyBlasts", "enemyForesight", "enemyPremonitions", "enemyRewinds", "enemyChipRewinds", "enemyNegates", "enemyLastWords", "characterPassives", "enemyStatsShown", "enemyDeathBeams", "ultimateWeaponOff", "enemyPacks", "enemyRaisers", "enemyEvasionFollows", "enemyImmunities", "enemyTickResist"):
  if not hasattr(utils, setting):
    print(f"[UTILS WARNING] utils.py has no {setting}, so the passive that uses it is off. Was an older copy of utils.py saved over a newer one?")
import item_helper  # the equipped item (items are in MongoDB), item_helper.py does what it does in battle
import achievement_helper  # achievements: what happens in every battle gets recorded for them ("track")

# Store global variable of turn order based on discord id so that battles dont get mixed up between users at same time
turnOrder = {}
whosTurn = {}
allAbilities = {}
battleStats = {}
battleEffects = {}  # global buffs and debuffs array for each battle (AA-EE stats) + every other status (stacks, taunts, burns...)
battleLog = {}      # what happened in the battle, shown to the user in the battle embed
battleInfo = {}     # round number, cooldowns, used ultimates, rewind snapshots, void spot, display names and the result

LOG_LIMIT = 40      # only remember the newest lines of each battle log (main.py shows as many as fit in the embed)

# Every effect inside battleEffects[discordID] is a dict like:
#   {"side": "players", "unit": "r_abraize", "name": "Productivity Time", "kind": "buff",
#    "stats": {"BB": 10, "CC": 10}, "turns": 3, "fresh": False}
# kind = "buff" / "debuff" (Options D and E, AA-EE stats), "status" (stacks, taunts, sleep...), "dot" (Burn, Bleed, Regeneration)
# turns = turns left (None = until it gets used up), fresh = made during the enemy turn so it starts counting next round


# ============================================================================
# START / ADVANCE / END (the functions main.py calls)
# ============================================================================

def startBattle(discordID, team, enemies, item=None, absorbed=(), fight=None):
  # absorbed = the foes inside the player's Ultimate Weapon, every enemy gets their base stats (also when it isn't equipped)
  print("Battle Started with user", discordID)
  weaponOff = any(enemy in ultimateWeaponOff for enemy in enemies)  # Cheegsprite: the Ultimate Weapon does nothing in this fight
  absorbed = [foe for foe in absorbed if enemyKind(foe) in enemyAttributes] if not weaponOff else []
  group = enemyGroups.get(fight) or next((group for group in enemyGroups.values() if group.get("enemies") == enemies), {})  # Heroes of Legend
  allAbilities[discordID] = getAllAbilities(discordID, team, enemies)
  turnOrder[discordID] = calculateTurnOrder(discordID, team, enemies)
  # Get hp and defense of players and place into battleEHP
  battleStats[discordID] = getStats(discordID, team, enemies, absorbed)
  battleEffects[discordID] = []
  battleLog[discordID] = []
  battleInfo[discordID] = {
    "round": 0,
    "phase": "players",       # "players" -> "enemies" -> "roundEnd"
    "names": getDisplayNames(team, enemies),
    "cooldowns": {},          # (side, unit, ability): first round it can be used again (Option H)
    "usedOnce": set(),        # (side, unit, ability) of "once" moves that were already used (ultimates)
    "snapshots": [],          # hp + effects at the start of the last 2 rounds (Option J Rewind)
    "voidSpot": None,         # SSR Trey's Reality Sink (Option M)
    "premonition": False,     # Rose's premonition: nobody gets to choose this round, everyone uses their basic attack
    "skipEnemyTurn": False,   # R Homestuck's Rules for thee: the next enemy turn gets skipped
    "pending": [],            # log lines waiting for the current move's line to be written first (defeats, explosions)
    "summonsDue": [],         # (side, summoner) for every enemy that is about to get summoned (Garry's Mod's Addonshields)
    "blownUp": False,         # the Courtyard Droll's Hidden C4 took the whole team down (he wins, even if it took him down too)
    "blastsDue": [],          # (side, unit, blast) for every enemy that is about to blow up (the Courtyard Droll's Hidden C4)
    "rewindsDue": [],         # (who rewinds, the ally that took the damage) for every Rewind that is about to happen (Dave)
    "fallen": [],             # enemies that went down in this move (Dave's Rewind can bring them back, enemyLastWords happen if not)
    "damageDone": {},         # round: [(enemy, damage)] the team's moves did (SSR Steven's Reopen Old Wounds)
    "stolenGrist": 0,         # Grist the Conquistador looted (enemyLoot), main.py takes it away unless the player wins
    "result": None,           # "victory" or "defeat" once the battle is decided
    "item": None,             # the equipped item (item_helper.battleStart fills this in)
    "absorbed": absorbed,     # the foes inside the Ultimate Weapon, main.py saves them when the player wins
    "oneDownWins": list(enemies) if group.get("oneDownWins") else [],  # the Giclops: beating any 1 of these wins the fight
    "released": False,        # they were let out in this battle (nothing else can be absorbed until the next one)
    "fight": fight,           # the /battle choice ("Jack Noir", "Ruffian"), for achievements
    "team": list(team),       # the team in its starting order (Jade's Spatial Shuffle changes the turn order), for achievements
    "track": achievement_helper.newTrack(),  # what happens in the battle, for achievements
    "cause": None,            # the move (or Burn / Bleed, a blast, last words) going on right now: what knocked a team member out
  }
  print("Turn order is:", turnOrder[discordID])
  strengthInNumbers(discordID)  # the Imp Gaggles start with their Strength in Numbers

  enemyNames = " & ".join(displayName(discordID, 'enemies', enemy) for enemy in enemies)
  addLog(discordID, f"⚔️ The battle against **{enemyNames}** begins!")
  if item and group.get("noItems"):
    addLog(discordID, "🚫 Items don't work in this fight.")
    item = None
  elif weaponOff and (item_helper.findItem(item_helper._items, item) or {}).get("effect") == "absorb":
    addLog(discordID, f"🚫 The **{item}** doesn't work in this fight.")
    item = None
  item_helper.battleStart(discordID, item)  # the equipped item's bonuses for the team
  if absorbed:
    attack, defense, evasion = absorbedStats(absorbed)
    addLog(discordID, f"⚜️ Absorbed: **{foeNames(absorbed)}** (all enemies get +{attack} ATK, +{defense} DEF and +{evasion} EVA)")
  if not group.get("goesFirst"):
    startRound(discordID)
  whosTurn[discordID] = turnOrder[discordID][0]
  if group.get("goesFirst") or item_helper.teamSkipsTurn(discordID):
    # the enemies go first, or the item (Protein Brick) made the team skip round 1: going on from the last team member runs the enemy turn first
    whosTurn[discordID] = turnOrder[discordID][turnOrder[discordID].index("0") - 1]
    nextTurn(discordID)

  print("Battle Start Configuration Finished", discordID)
  # should return character abilities from characterattributes for first character on team
  return allAbilities[discordID]['players'][whosTurn[discordID]]

def advanceBattle(discordID, abilityUsed, target=None):
  # once everything with configuration is finished then startBattle will end and return with first character on team abilities
  # then if any button is pressed from main.py that isnt retreat it should call advanceBattle
  # abilityUsed = which ability button (0 = Ab1 up to 2, 3 = ult, "skip" = the Skip button), target = unit picked for Option F / G (None = picked automatically)
  # it does all the calculations and updates all the stored data for that battle (hp, buffs/debuffs, cooldowns)
  # then it returns the abilities for the next character in the turn order (None once the battle is over)
  if not battleExists(discordID) or battleInfo[discordID]['result']:
    return None

  actor = whosTurn[discordID]
  abilities = allAbilities[discordID]['players'][actor]
  abilityNames = list(abilities.keys())
  if abilityUsed == "skip":
    # the Skip button: skipMove in utils.py (Option Z), only this character's action is skipped
    abilityName, options = "Skip", skipMove
  else:
    if abilityUsed is None or not 0 <= abilityUsed < len(abilityNames):
      print("Invalid ability", abilityUsed, "for", actor)
      return abilities
    abilityName = abilityNames[abilityUsed]
    ready, reason = abilityStatus(discordID, 'players', actor, abilityName)
    if not ready:
      print(f"{actor} can't use {abilityName} right now ({reason})")
      return abilities
    options = abilities[abilityName]

  print(f"Round {battleInfo[discordID]['round']}: {actor} used {abilityName}" + (f" on {target}" if target else ""))
  extraTurn = optionChecks(discordID, 'players', actor, abilityName, options, target)

  if checkBattleOver(discordID):
    return None
  if extraTurn and isAlive(discordID, 'players', actor):
    addLog(discordID, f"⏩ **{displayName(discordID, 'players', actor)}** gets to go again!")
  else:
    nextTurn(discordID)
  if battleInfo[discordID]['result']:
    return None
  return allAbilities[discordID]['players'][whosTurn[discordID]]

def endBattle(discordID, reason):
  # 0 == reason is retreat
  # 1 == reason is all characters defeated
  # 2 == reason is victory
  # 3 == reason is the battle timed out (nobody pressed a button)
  # 4 == reason is something broke
  if 0 == reason:
    print("User", discordID, "has retreated.")
  elif 1 == reason:
    print("User", discordID, "has failed.")
  elif 2 == reason:
    print("User", discordID, "is victorious!")
  elif 3 == reason:
    print("User", discordID, "waited too long")
  else:
    print("Error with battle: ", discordID)
  print("Battle ended with user, now cleanup for ", discordID)
  # discard battle and cleanup
  for battleData in (turnOrder, whosTurn, allAbilities, battleStats, battleEffects, battleLog, battleInfo):
    battleData.pop(discordID, None)


# ============================================================================
# TURN ORDER / ROUNDS
# ============================================================================

def nextTurn(discordID):
  # Moves whosTurn to the next player that can act. Reaching "0" in the turn order runs the enemy turn
  # (which also ends the round), then it carries on from the top of the team
  order = turnOrder[discordID]
  index = order.index(whosTurn[discordID]) + 1
  if battleInfo[discordID].pop('endTeamTurn', False):
    index = order.index("0")  # SSR Sam's Take that Chance: the rest of the team's turn is skipped, the enemies go right now
  for _ in range(1000):  # safety net so a logic bug can't freeze the bot
    if battleInfo[discordID]['result']:
      return
    if index == 0 and not battleInfo[discordID]['premonition'] and item_helper.teamSkipsTurn(discordID):
      index = order.index("0")  # the item (Protein Brick) made the whole team skip this round, so the enemies go
    if index >= len(order) or order[index] == "0":
      print("Enemy turn, no abilities to return")
      enemyTurn(discordID)
      index = 0
      continue
    unit = order[index]
    index += 1
    if not isAlive(discordID, 'players', unit):
      continue
    skipping = skipsTurn(discordID, 'players', unit)
    if skipping:
      icon, reason = skipping.get('skipText', ("💤", "is fast asleep"))  # Channeling / Stunned (SR Binktop) say why
      addLog(discordID, f"{icon} **{displayName(discordID, 'players', unit)}** {reason} and skips their turn.")
      continue
    if battleInfo[discordID]['premonition']:
      # Rose's premonition: they use their basic attack (their first move) on their own
      whosTurn[discordID] = unit
      basic, options = next(iter(allAbilities[discordID]['players'][unit].items()))
      optionChecks(discordID, 'players', unit, basic, options)
      checkBattleOver(discordID)
      continue
    whosTurn[discordID] = unit
    print("Next turn is for", unit)
    return
  raise RuntimeError(f"Turn order got stuck for battle {discordID}")

def enemyTurn(discordID):
  # Every enemy uses all of its moves (enemyAttributes "Moves"), then the round ends and the next one starts
  print("Enemy turn for user", discordID)
  info = battleInfo[discordID]
  info['phase'] = 'enemies'

  # Cheegsprite's Super Death Beam Laser (enemyDeathBeams in utils.py): a secret chance every turn that the whole team goes down,
  # nothing stops it (not even a skipped turn)
  for enemy in aliveUnits(discordID, 'enemies'):
    beam = battleStats[discordID]['enemies'][enemy].get('deathBeam')
    if beam and random.random() * 100 < beam['chance']:
      addLog(discordID, f"💥 **{displayName(discordID, 'enemies', enemy)}** used his Ultimate, **{beam['name']}**! The whole team goes down!")
      for stats in battleStats[discordID]['players'].values():
        stats['ehp'] = 0
      battleEffects[discordID] = [effect for effect in battleEffects[discordID] if effect['side'] != 'players']
      checkBattleOver(discordID)
      return

  # R Homestuck's Rules for thee: the enemies don't get to do anything this turn
  skipped = info['skipEnemyTurn']
  info['skipEnemyTurn'] = False
  if skipped:
    addLog(discordID, "⛔ The enemies' turn was skipped!")
  else:
    skipped = item_helper.enemiesSkipTurn(discordID)  # skip_enemy_turns items (Samsung Camera) skip their first turns

  # get first enemy then next enemy until all have gone (nobody when the turn was skipped)
  for enemy in ([] if skipped else list(battleStats[discordID]['enemies'].keys())):
    if info['result']:
      break
    if not isAlive(discordID, 'enemies', enemy):
      continue
    # Motionless (from Nihilism) only lasts until the enemy's own next turn
    removeStatus(discordID, 'enemies', enemy, "Motionless")
    if findEffect(discordID, 'enemies', enemy, "Nihilism", 'status'):
      nihilismTurn(discordID, enemy)
      checkBattleOver(discordID)
      continue
    skipping = skipsTurn(discordID, 'enemies', enemy)
    if skipping:
      icon, reason = skipping.get('skipText', ("💤", "can't move"))  # Stunned (R Freeman2's Charging Tackle) says why
      addLog(discordID, f"{icon} **{displayName(discordID, 'enemies', enemy)}** {reason} and skips its turn.")
      continue
    # SSR Sam's Indecision: every stack is a chance the enemy is too confused to do anything this turn
    confused = next((effect for effect in getEffects(discordID, 'enemies', enemy) if effect.get('confuseChance')), None)
    if confused and random.randint(1, 100) <= confused['confuseChance'] * confused['stacks']:
      addLog(discordID, f"❓ **{displayName(discordID, 'enemies', enemy)}** is confused by {confused['name']} and doesn't attack this turn.")
      continue

    movesLeft = battleStats[discordID]['enemies'][enemy]['moves']
    # a wound up move (Garry's Mod's Addon-Smash!) goes off first and counts as 1 of the enemy's moves this turn
    windUp = windingUp(discordID, 'enemies', enemy)
    if windUp:
      removeEffect(discordID, windUp)
      letters, params = splitOptions(allAbilities[discordID]['enemies'][enemy][windUp['windUpMove']])
      optionChecks(discordID, 'enemies', enemy, windUp['windUpMove'], letters + [dict(params, windUp=None)])
      checkBattleOver(discordID)
      movesLeft -= 1

    # pick a move for each of the moves the enemy has (same chance for each ability), "goesFirst" moves
    # (the Teniente's Code of Honour) are put at the front so their buffs count for the attacks after them
    enemyAbilitiesList = allAbilities[discordID]['enemies'][enemy]
    usable = [name for name in enemyAbilitiesList if abilityStatus(discordID, 'enemies', enemy, name)[0]]
    # "useWhenReady" moves (John's Windy Thing) are never random, they take the first of the enemy's moves when they can be used
    ready = [name for name in usable if splitOptions(enemyAbilitiesList[name])[1].get('useWhenReady')]
    usable = [name for name in usable if name not in ready]
    picks = [random.choice(usable) for _ in range(movesLeft)] if usable else []
    picks = (ready + picks)[:movesLeft]
    goesFirst = lambda name: bool(splitOptions(enemyAbilitiesList[name])[1].get('goesFirst'))
    picks.sort(key=goesFirst, reverse=True)
    # ...and only happen once a turn, picking one again turns into a different move
    others = [name for name in usable if not goesFirst(name)] or usable
    picks = picks[:1] + [random.choice(others) if goesFirst(name) else name for name in picks[1:]]
    # "onlyLast" moves (the Giclops Body's Slam) can only be the enemy's last move of the turn, earlier they turn into a different move
    onlyLast = lambda name: bool(splitOptions(enemyAbilitiesList[name])[1].get('onlyLast'))
    notLast = [name for name in usable if not onlyLast(name)]
    picks = [random.choice(notLast) if onlyLast(name) and n < len(picks) - 1 and notLast else name for n, name in enumerate(picks)]

    # repeat for number of moves enemy has
    stats = battleStats[discordID]['enemies'][enemy]
    for selectedAbility in picks:
      if info['result'] or not isAlive(discordID, 'enemies', enemy):
        break
      # "nextMove": the move before decided what this one is (Code of Honour -> Thrust, Battle Cry -> Stab or Slash),
      # even when that move was the last one of the enemy's previous turn
      forced = [name for name in stats.pop('nextMove', []) if abilityStatus(discordID, 'enemies', enemy, name)[0]]
      if forced:
        selectedAbility = random.choice(forced)
      if not abilityStatus(discordID, 'enemies', enemy, selectedAbility)[0]:
        continue  # a move with a cooldown that was picked twice
      print(f"Enemy {enemy} selected ability:", selectedAbility)
      optionChecks(discordID, 'enemies', enemy, selectedAbility, enemyAbilitiesList[selectedAbility])
      params = splitOptions(enemyAbilitiesList[selectedAbility])[1]
      if params.get('nextMove'):
        stats['nextMove'] = params['nextMove']
      checkBattleOver(discordID)
      if windingUp(discordID, 'enemies', enemy) or params.get('endsTurn'):
        break  # winding up (Addon-Smash!) and "endsTurn" moves (Riposte) take the rest of the enemy's turn

  # SSR Sam's Take that Chance: the team gets its reward now that the enemies went
  chance = info.pop('chance', None)
  if chance and not info['result']:
    takeThatChance(discordID, *chance)
  if not info['result']:
    endRound(discordID)
    checkBattleOver(discordID)
  if not info['result']:
    startRound(discordID)

def nihilismTurn(discordID, enemy):
  # SSR Scottie's Nihilism (Option P) takes over the enemy's whole turn:
  # 1/3 it hurts itself, 1/3 it attacks one of its allies, 1/3 it lies motionless (every attack on it lands)
  name = displayName(discordID, 'enemies', enemy)
  allies = [other for other in aliveUnits(discordID, 'enemies') if other != enemy]
  event = random.randint(1, 3)
  if event == 2 and not allies:
    event = 1  # nobody else to hit so it hurts itself
  if event == 3:
    addStatus(discordID, 'enemies', enemy, "Motionless", turns=1, addStacks=0, sureHitAgainst=True)
    addLog(discordID, f"🌀 **{name}** is lost in Nihilism and lies motionless... every attack on it will land!")
    return
  victim = enemy if event == 1 else random.choice(allies)
  total = 0
  for move in range(battleStats[discordID]['enemies'][enemy]['moves']):
    if not isAlive(discordID, 'enemies', victim):
      break
    damage, note = computeDamage(discordID, 'enemies', enemy, 'enemies', victim, {})
    total += dealDamage(discordID, 'enemies', victim, damage)
  if victim == enemy:
    addLog(discordID, f"🌀 **{name}** is lost in Nihilism and hurts itself for {total} damage!")
  else:
    addLog(discordID, f"🌀 **{name}** is lost in Nihilism and attacks its ally **{displayName(discordID, 'enemies', victim)}** for {total} damage!")

def startRound(discordID):
  info = battleInfo[discordID]
  info['round'] += 1
  info['phase'] = 'players'
  takeSnapshot(discordID)
  addLog(discordID, f"**— Round {info['round']} —**")
  for stats in [*battleStats[discordID]['enemies'].values(), *battleStats[discordID]['players'].values()]:
    stats['tookThisTurn'] = 0  # Dave's Rewind, the Timetables item
  # Rose's premonition (enemyPremonitions in utils.py): nextTurn makes everyone use their basic attack this round
  info['premonition'] = False
  for enemy in aliveUnits(discordID, 'enemies'):
    everyTurns = battleStats[discordID]['enemies'][enemy].get('premonition')
    if everyTurns and info['round'] % everyTurns == 0:
      info['premonition'] = True
      addLog(discordID, f"🔮 **{displayName(discordID, 'enemies', enemy)}**'s premonition comes true: everyone uses their basic attack!")
  if info['premonition']:
    info['track']['premonitions'].append(info['round'])  # achievements (I Knew You'd Say That)
  item_helper.roundStart(discordID)  # items that do something at the start of a round (heals, bonuses wearing off)

def endRound(discordID):
  # End of a full round: lingering effects tick (Option M), the Void Spot grows, then every timer counts down by 1
  info = battleInfo[discordID]
  info['phase'] = 'roundEnd'

  # Option M: Burn / Bleed / Regeneration (stacks of the same one are added together into 1 log line)
  groups = {}
  for effect in battleEffects[discordID]:
    if effect['kind'] == 'dot' and not effect['fresh']:
      groups.setdefault((effect['side'], effect['unit'], effect['name']), []).append(effect)
  for (side, unit, name), effects in groups.items():
    if not isAlive(discordID, side, unit) or effects[0] not in battleEffects[discordID]:
      continue  # (Dave's chip damage Rewind took the rest of the ally's Burn / Bleed off)
    amount = sum(max(1, round(maxHP(discordID, side, unit) * effect['percent'] / 100)) for effect in effects)
    who = displayName(discordID, side, unit)
    stacks = f" x{len(effects)}" if len(effects) > 1 else ""
    if effects[0]['heal']:
      healed = healUnit(discordID, side, unit, amount)
      addLog(discordID, f"💚 **{who}** heals {healed} HP from {name}")
    elif isDamageImmune(discordID, side, unit):
      addLog(discordID, f"🛡️ **{who}** is protected from {name}{stacks}")  # SR Noah's Defense Lawyer
    elif ticksStopped(discordID, side, unit):
      addLog(discordID, f"🛡️ **{who}**'s {name}{stacks} does nothing ({ticksStopped(discordID, side, unit)['name']})")  # SSR Sam's Branching Pathways
    else:
      notes = []
      # the Giclops (enemyTickResist in utils.py) takes less from it
      resist = (battleStats[discordID][side][unit].get('tickResist') or {}).get(name, 0)
      if resist:
        amount = max(1, round(amount * (1 - resist / 100)))
        notes.append(f"{resist:g}% less")
      info['cause'] = name  # achievements: what knocked a team member out, and how much damage it did
      dealt = dealDamage(discordID, side, unit, amount, chip=True, notes=notes)
      info['cause'] = None
      info['track']['dot'][(side, unit, name)] = info['track']['dot'].get((side, unit, name), 0) + dealt
      icon = "🔥" if name == "Burn" else "🩸"
      addLog(discordID, f"{icon} **{who}** takes {dealt} damage from {name}{stacks}{noteText(notes)}")
  if checkBattleOver(discordID):
    return

  # SSR AJ's Lifeforce: heals the teammate with the lowest % of their hp every turn
  for effect in [effect for effect in battleEffects[discordID] if effect.get('healLowest') and not effect['fresh']]:
    side, team = effect['side'], aliveUnits(discordID, effect['side'])
    if not team or not isAlive(discordID, side, effect['unit']):
      continue
    target = min(team, key=lambda unit: battleStats[discordID][side][unit]['ehp'] / maxHP(discordID, side, unit))
    healed = healUnit(discordID, side, target, maxHP(discordID, side, target) * effect['healLowest'] / 100)
    addLog(discordID, f"💚 **{displayName(discordID, side, effect['unit'])}**'s {effect['name']} heals **{displayName(discordID, side, target)}** for {healed} HP")

  tickVoidSpot(discordID)
  if checkBattleOver(discordID):
    return

  # count down every timer, effects made during the enemy turn ("fresh") start counting from now on
  expired = []
  for effect in list(battleEffects[discordID]):
    if effect.get('turns') is None:
      continue
    if effect.get('fresh'):
      effect['fresh'] = False
      continue
    effect['turns'] -= 1
    if effect['turns'] <= 0:
      removeEffect(discordID, effect)
      expired.append(effect)
  for effect in expired:
    # Option K: when Sleep wears off the wake up buff kicks in
    wake = effect.get('onExpire')
    if wake and isAlive(discordID, effect['side'], effect['unit']):
      applyStatChange(discordID, effect['side'], effect['unit'], wake['name'], wake['stats'], wake['turns'], 'buff')
      addLog(discordID, f"☀️ **{displayName(discordID, effect['side'], effect['unit'])}** woke up: {formatStats(wake['stats'])}{turnsText(wake['turns'])}")
    # SR Binktop's Annihilating Slash: Channeling ran out without him getting hit, so the slash goes off
    if effect.get('release') and isAlive(discordID, effect['side'], effect['unit']):
      releaseChannel(discordID, effect)
    # SSR Steven's Ragebait: the % of his max hp he lost becomes an attack buff
    if effect.get('hpLost') and isAlive(discordID, effect['side'], effect['unit']):
      gained = {"BB": max(1, round(effect['hpLost'] / maxHP(discordID, effect['side'], effect['unit']) * 100))}
      applyStatChange(discordID, effect['side'], effect['unit'], effect['name'], gained, effect['attackTurns'], 'buff')
      addLog(discordID, f"😡 **{displayName(discordID, effect['side'], effect['unit'])}** lost {effect['hpLost']} HP: {formatStats(gained)}{turnsText(effect['attackTurns'])}")
  # enemies that blow up from / get summoned by damage at the end of the round (Burn, Bleed, Void Spot) do it now that the timers are done
  afterMove(discordID)
  clampAllHP(discordID)
  achievement_helper.checkMoment(discordID)

def tickVoidSpot(discordID):
  # SSR Trey's Reality Sink (Option M): +100% power every turn, after 3 turns it bursts on every enemy
  info = battleInfo[discordID]
  spot = info['voidSpot']
  if not spot:
    return
  spot['power'] += spot['growPerTurn']
  spot['turns'] -= 1
  if spot['turns'] > 0:
    return
  info['voidSpot'] = None
  ownerSide, owner = spot['owner']
  foeSide = otherSide(ownerSide)
  attack = attackStat(discordID, ownerSide, owner) if isAlive(discordID, ownerSide, owner) else battleStats[discordID][ownerSide][owner]['attack']
  blasts = []
  before = rememberEnemies(discordID, ownerSide)
  for foe in aliveUnits(discordID, foeSide):
    damage = max(1, round(attack * spot['power'] / 100 * damageTakenMultiplier(discordID, foeSide, foe)))
    blasts.append((foe, dealDamage(discordID, foeSide, foe, damage)))
  negated = negateAttack(discordID, owner, before)
  hits = ", ".join(f"**{displayName(discordID, foeSide, foe)}** for {damage}" for foe, damage in blasts)
  addLog(discordID, f"🌀 The Void Spot bursts at {spot['power']}% power and hits {hits}!")
  if negated:
    addLog(discordID, negated)

def checkBattleOver(discordID):
  # Returns "victory" / "defeat" once one side is out of units, otherwise None
  info = battleInfo[discordID]
  if info['result']:
    return info['result']
  if not aliveUnits(discordID, 'enemies'):
    processLastWords(discordID)  # Jade's Doggysplosion goes off even if she was the last one
  downed = any(not isAlive(discordID, 'enemies', unit) for unit in info.get('oneDownWins', []))  # the Giclops: either half is enough
  if (downed or not aliveUnits(discordID, 'enemies')) and not info['blownUp']:
    info['result'] = 'victory'
  elif not aliveUnits(discordID, 'players'):
    info['result'] = 'defeat'
  else:
    return None
  flushLog(discordID)
  addLog(discordID, "🏆 **Victory!**" if info['result'] == 'victory' else "☠️ **Your team was defeated...**")
  print("Battle over for", discordID, "->", info['result'])
  return info['result']


# ============================================================================
# ABILITIES (players and enemies both go through here)
# ============================================================================

def splitOptions(options):
  # ['C', 'D', {"buff": ...}] -> (['C', 'D'], {"buff": ...}), the dict at the end holds the numbers
  if options and isinstance(options[-1], dict):
    return list(options[:-1]), options[-1]
  return list(options), {}

def isAttack(options):
  # does the move hit for damage (Option A, also when only some of its random outcomes do, like Pick Up)
  letters, params = splitOptions(options)
  return 'A' in letters or any(isAttack(outcome) for outcome in params.get('outcomes', []))

def optionChecks(discordID, side, actor, abilityName, options, chosenTarget=None, counter=False):
  # would love to move all options to this function somehow in the future -> done, every move for players AND enemies runs here
  # Uses the option letters + numbers from utils.py, writes the move to the battle log
  # counter = True for counter attacks (SR Freeman's Hide, SR Binktop's Parry), those don't put the move on cooldown
  # Returns True when the user gets another turn straight away (Fast Forward)
  letters, params = splitOptions(options)
  info = battleInfo[discordID]
  move = {"side": side, "actor": actor, "ability": abilityName, "parts": [], "lucky": 'O' in letters, "flavor": params.get('flavor'),
          # for achievements: when, the letters / numbers it really used (resolveMove), what was on the user and the other side
          "round": info['round'], "counter": counter, "letters": letters, "params": params, "teamAlive": len(aliveUnits(discordID, side)),
          "actorEffects": {effect['name'] for effect in getEffects(discordID, side, actor)},
          "foeEffects": {effect['name'] for foe in aliveUnits(discordID, otherSide(side)) for effect in getEffects(discordID, otherSide(side), foe)}}
  outerCause, info['cause'] = info['cause'], move

  # Option I: stacks like "Accelerated" disappear as soon as the user does a different move
  clearStacksOnOtherMove(discordID, side, actor, params)
  # R Jaiden's Commitment: a Committed unit can't miss during this turn, then it runs out (taken off further down)
  committed = [effect for effect in getEffects(discordID, side, actor) if effect.get('sureHits') and not effect.get('allTurn')]
  # SSR Casey's Refrain: using the remembered move again does more damage (hostileMove), counter attacks don't count
  refrain = None if counter else next((effect for effect in getEffects(discordID, side, actor) if effect.get('refrainBoost')), None)
  encore = refrain and refrain.get('melody') == abilityName
  if encore:
    move['boost'] = 1 + refrain['refrainBoost'] / 100
    move['parts'].append(f"plays the Refrain 🎶 (+{refrain['refrainBoost']:g}% damage)")
  # the Draconian Dignitary's Careful Planning: the move that can't miss does more damage too
  for effect in committed:
    if effect.get('damageBoost'):
      move['boost'] = move.get('boost', 1) * (1 + effect['damageBoost'] / 100)
      move['parts'].append(f"{effect['name']} 🎯 (+{effect['damageBoost']:g}% damage)")

  before = rememberEnemies(discordID, side)  # Dave (enemyNegates)
  extraTurn = False
  if 'O' in letters and 'chance' in params and random.randint(1, 100) > params['chance']:
    # Option O: luck based move that didn't work this time
    move['parts'].append(params.get('failText', "but nothing happened..."))
  elif 'O' in letters and params.get('outcomes'):
    # Option O: pick 1 of the outcomes at random and do that instead ("weights" = how likely each one is, otherwise all equal)
    outcomeLetters, outcomeParams = splitOptions(random.choices(params['outcomes'], weights=params.get('weights'))[0])
    if outcomeParams.get('outcomeText'):
      move['parts'].append(outcomeParams['outcomeText'])
    extraTurn = resolveMove(discordID, move, outcomeLetters, outcomeParams, chosenTarget)
  else:
    extraTurn = resolveMove(discordID, move, letters, params, chosenTarget)

  # Option H: cooldown, "once": ultimates only work 1 time per battle (counter attacks leave both alone)
  key = (side, actor, abilityName)
  if 'H' in letters and not counter:
    info['cooldowns'][key] = info['round'] + params.get('cooldown', 1) + 1
  if params.get('once') and not counter:
    info['usedOnce'].add(key)
  for effect in committed:
    removeEffect(discordID, effect)
  if encore:
    removeEffect(discordID, refrain)
  elif refrain and not refrain.get('melody') and isAttack(options) and isAlive(discordID, side, actor):
    refrain['melody'] = abilityName
    move['parts'].append(f"the Melody of {abilityName} is remembered 🎵")

  negated = negateAttack(discordID, actor, before)
  writeMoveLog(discordID, move)
  if negated:
    addLog(discordID, negated)
  # SR Binktop's Parry: his counter attacks go after the attack they answer, so the log reads in order
  for counterSide, countering, counterName, attacker in move.get('counters', []):
    if isAlive(discordID, counterSide, countering) and isAlive(discordID, side, attacker):
      optionChecks(discordID, counterSide, countering, counterName, allAbilities[discordID][counterSide][countering][counterName], attacker, counter=True)
  # the Courtyard Droll's C4 goes off, Dave rewinds, and enemies summoned by this move's damage (Garry's Mod) come in, after it is in the log
  afterMove(discordID)
  info['track']['moves'].append(move)
  info['cause'] = outerCause
  achievement_helper.checkMoment(discordID)
  return extraTurn

def resolveMove(discordID, move, letters, params, chosenTarget):
  # Does what the letters say, in this order: costs, buffs (D), self debuffs (E), statuses (I K L N P), Rewind (J),
  # lingering effects on your side (M) and then everything aimed at the other side (A B E F M P)
  side, actor = move['side'], move['actor']
  parts = move['parts']
  move['letters'], move['params'] = letters, params  # what really happens (a random outcome has its own), for achievements
  info = battleInfo[discordID]
  turns = params.get('turns', 1)

  # Option Z: skip move (for dev)
  if 'Z' in letters:
    parts.append(params.get('skipText', "but nothing happened (this move isn't finished yet)"))
    return False

  # windUp (Garry's Mod's Addon-Smash!): this time the move only winds up, enemyTurn makes it really happen next turn
  if params.get('windUp'):
    addStatus(discordID, side, actor, params['windUp'], addStacks=0, windUpMove=move['ability'])
    parts.append(f"{params.get('windUpText', 'winds up')}... (it hits next turn)")
    return False
  if params.get('releaseText'):
    parts.append(params['releaseText'])

  # costs / gains for the user
  if params.get('selfDamage'):
    parts.append(f"paid {payHP(discordID, side, actor, params['selfDamage'])} HP")
  if params.get('selfHeal'):
    parts.append(f"healed {healUnit(discordID, side, actor, maxHP(discordID, side, actor) * params['selfHeal'] / 100)} HP")
  if params.get('selfHealHP'):
    parts.append(f"healed {healUnit(discordID, side, actor, params['selfHealHP'])} HP")
  if params.get('missNextAttack'):
    # R Max's Brick Eating: the next attack misses no matter what (hostileMove uses it up)
    addStatus(discordID, side, actor, params['missNextAttack'], addStacks=0, sureMiss=True)
    parts.append("the next attack will miss")
  if params.get('skipEnemyTurn'):
    # R Homestuck's Rules for thee (enemyTurn does the skipping)
    info['skipEnemyTurn'] = True
    parts.append("the enemies lose their next turn")
  if params.get('cleanseSelf'):
    # the Giclops Head's Eye Cleanse
    cleanse(discordID, side, actor)
    parts.append("cleared all debuffs on self ✨")
  if params.get('cleanseTeam'):
    # Rose's Lessons in Showmanship
    team = aliveUnits(discordID, side)
    for unit in team:
      cleanse(discordID, side, unit)
    parts.append(f"cleared all debuffs on {groupName(discordID, side, team, actor)} ✨")
  if params.get('shuffleTeam'):
    parts.append(shuffleTeam(discordID))  # Jade's Spatial Shuffle
  if params.get('allyCost'):
    # every other teammate pays a % of their max hp (like the other hp costs, it can't knock anyone out)
    paid = [f"**{displayName(discordID, side, unit)}** lost {payHP(discordID, side, unit, maxHP(discordID, side, unit) * params['allyCost'] / 100)} HP"
            for unit in aliveUnits(discordID, side) if unit != actor]
    if paid:
      parts.append(", ".join(paid))

  # Option D: buffs for your own side (whole team with C, picked teammate with G, otherwise yourself)
  if 'D' in letters:
    targets = friendlyTargets(discordID, side, actor, letters, chosenTarget, params)
    who = groupName(discordID, side, targets, actor)
    # SSR Casey's Ballad of Fortune: a teammate who already went this round gets it for their turn next round
    order = turnOrder[discordID]
    if params.get('coversTheirTurn') and any(order.index(target) < order.index(actor) for target in targets):
      turns += 1
    stats = dict(params.get('buff', {}))
    if 'I' in letters and 'buffPerStack' in params:
      # Option I: the buff is multiplied by how many stacks you have (Lock the fuck in + Baller)
      perStack = params['buffPerStack']
      count = stackCount(discordID, side, actor, perStack['name'])
      for code, amount in perStack['stats'].items():
        stats[code] = stats.get(code, 0) + amount * count
      if count == 0:
        parts.append(f"no {perStack['name']} stacks to use")
    stats = {code: amount for code, amount in stats.items() if amount}
    if stats:
      for target in targets:
        applyStatChange(discordID, side, target, move['ability'], stats, turns, 'buff', params.get('buffName'))
      parts.append(f"{formatStats(stats)}{'' if who == 'self' else ' for ' + who}{turnsText(turns)}")
    # allyBuff (R Freeman2's Huss): every other teammate gets its own buff at the same time
    allies = [unit for unit in aliveUnits(discordID, side) if unit != actor] if params.get('allyBuff') else []
    for ally in allies:
      applyStatChange(discordID, side, ally, move['ability'], params['allyBuff'], turns, 'buff', params.get('buffName'))
    if allies:
      others = groupName(discordID, side, allies) if len(allies) == 1 else "the rest of the team"
      parts.append(f"{formatStats(params['allyBuff'])} for {others}{turnsText(turns)}")
    if params.get('heal') or params.get('healHP'):
      healed = sum(healUnit(discordID, side, target, maxHP(discordID, side, target) * params.get('heal', 0) / 100 + params.get('healHP', 0))
                   for target in targets)
      parts.append(f"healed {healed} HP" if who == 'self' else f"healed {who} for {healed} HP")
    if params.get('debuffImmune'):
      for target in targets:
        cleanse(discordID, side, target)
        addStatus(discordID, side, target, "Stabilized", turns=turns, addStacks=0, debuffImmune=True)
      parts.append(f"{'self' if who == 'self' else who} can't be debuffed{turnsText(turns)}")
    if params.get('damageImmune'):
      # SR Noah's Defense Lawyer: no damage at all while it lasts
      for target in targets:
        addStatus(discordID, side, target, "Lawyered Up", turns=turns, addStacks=0, damageImmune=True)
      parts.append(f"{'self' if who == 'self' else who} can't take damage{turnsText(turns)}")
    if params.get('barrier'):
      # SSR Hazi's Defiance: a Barrier of a % of the user's max hp, it takes damage before hp does (shieldDamage),
      # and an attack that breaks it gets the "counter" move back from the user (hitBacks)
      barrier = params['barrier']
      amount = max(1, round(maxHP(discordID, side, actor) * barrier['percentMaxHP'] / 100))
      for target in targets:
        addStatus(discordID, side, target, "Barrier", turns=turns, addStacks=0, barrier=amount, counterBy=actor, breakCounter=barrier.get('counter'))
      parts.append(f"Barrier of {amount} HP on {who}{turnsText(turns)}")
    if params.get('debuffResist'):
      # SSR Sam's Mind Palace: debuffs from the other side are weaker while it lasts (debuffShare)
      for target in targets:
        addStatus(discordID, side, target, move['ability'], turns=turns, addStacks=0, debuffResist=params['debuffResist'])
      parts.append(f"debuffs on {who} are {params['debuffResist']:g}% weaker{turnsText(turns)}")
    if params.get('sureHitsNextTurn'):
      # R Jaiden's Commitment: every attack they make on their next turn hits (optionChecks takes it off after that turn)
      for target in targets:
        addStatus(discordID, side, target, params['sureHitsNextTurn'], addStacks=0, sureHits=True, damageBoost=params.get('sureHitsDamage'))
      if params.get('sureHitsDamage'):
        parts.append(f"the next move can't miss and deals {params['sureHitsDamage']:g}% more damage")
      else:
        parts.append(f"{'self' if who == 'self' else who} can't miss next turn")
    if params.get('sureHitsForTurns'):
      # Dave's Record Scratch: every attack they make while it lasts hits
      for target in targets:
        addStatus(discordID, side, target, params['sureHitsForTurns'], turns=turns, addStacks=0, sureHits=True, allTurn=True)
      parts.append(f"{'self' if who == 'self' else who} can't miss{turnsText(turns)}")
    if params.get('reverseDebuffs'):
      # SSR Casey's Grand Finale
      reversedCount = sum(reverseDebuffs(discordID, side, target) for target in targets)
      parts.append(f"reversed {reversedCount} debuff{'' if reversedCount == 1 else 's'} 🎶" if reversedCount else "no debuffs to reverse")
    if params.get('crit'):
      # SSR Casey's Ballad of Fortune and Grand Finale: item_helper.criticalHit (the Lucky Coin code) rolls it
      crit = params['crit']
      for target in targets:
        addStatus(discordID, side, target, crit['name'], turns=None if crit.get('nextHit') else turns, addStacks=0,
                  critChance=crit['chance'], critMultiplier=crit['multiplier'], critNextHit=crit.get('nextHit'))
      parts.append(f"{crit['chance']:g}% critical chance for {who}{' on their next hit' if crit.get('nextHit') else turnsText(turns)}")
    if params.get('refrain'):
      # SSR Casey's Refrain (optionChecks remembers the Melody and makes it stronger)
      for target in targets:
        addStatus(discordID, side, target, "Refrain", addStacks=0, refrainBoost=params['refrain'])
      parts.append(f"listening for {who}'s Melody 🎵")

  # selfDebuff (SSR Steven's Gussy Charge): a debuff on the user, E can't do that in a move that is aimed at the enemies
  if params.get('selfDebuff'):
    stats = {code: -amount for code, amount in params['selfDebuff'].items()}
    if applyStatChange(discordID, side, actor, move['ability'], stats, turns, 'debuff', params.get('debuffName'), resistable=False):
      parts.append(f"{formatStats(stats)}{turnsText(turns)}")

  # Option E with no enemy target letter: the debuff lands on yourself (Sleep) or a random teammate (Option O, Plunder)
  hostile = 'A' in letters or 'B' in letters or 'F' in letters
  if 'E' in letters and not hostile:
    if 'O' in letters and params.get('randomAlly'):
      teammates = [unit for unit in aliveUnits(discordID, side) if unit != actor]
      victims = [random.choice(teammates)] if teammates else []
    else:
      victims = [actor]
    stats = {code: -amount for code, amount in params.get('debuff', {}).items()}
    landed = [victim for victim in victims if applyStatChange(discordID, side, victim, move['ability'], stats, turns, 'debuff', params.get('debuffName'), resistable=False)]
    if landed:
      who = groupName(discordID, side, landed, actor)
      parts.append(f"{formatStats(stats)}{'' if who == 'self' else ' on ' + who}{turnsText(turns)}")

  # Option K: Sleep, skip your next turn then wake up with a buff (wake up happens in endRound)
  if 'K' in letters:
    wake = {"name": move['ability'], "stats": params.get('wakeBuff', {}), "turns": params.get('wakeTurns', 1)}
    addStatus(discordID, side, actor, "Asleep", turns=params.get('sleepTurns', 1) + 1, addStacks=0, skipTurn=True, onExpire=wake)
    parts.append(f"fell asleep 💤 (skips next turn, then wakes up with {formatStats(wake['stats'])})")

  # Option L: Taunt, enemies' single target attacks have to go at you
  if 'L' in letters:
    tauntTurns = params.get('taunt', 1)
    addStatus(discordID, side, actor, "Taunt", turns=tauntTurns, addStacks=0, taunt=True)
    parts.append(f"is drawing all attacks{turnsText(tauntTurns)}")

  # a stance that skips the user's turns while it lasts. SSR Hazi's Retribution: part of the damage they take is stored (shieldDamage),
  # SSR Sam's Branching Pathways: every attack on them gets countered (like Parry), debuffs on their team are weaker (debuffShare)
  # and Burn / Bleed don't hurt them (endRound)
  if params.get('stance'):
    stance = params['stance']
    addStatus(discordID, side, actor, stance['name'], turns=turns, addStacks=0, skipTurn=True, skipText=("🛡️", f"holds the {stance['name']} stance"),
              storeDamage=stance.get('storePercent'), counterOnHit=stance.get('counter'), counterText="counters" if stance.get('counter') else None,
              teamDebuffResist=stance.get('teamDebuffResist'), stopsTicks=stance.get('stopsTicks'))
    does = ["their turns are skipped"]
    if stance.get('storePercent'):
      does.append(f"{stance['storePercent']:g}% of the damage they take is stored as Rage")
    if stance.get('counter'):
      does.append(f"every attack on them gets countered with {stance['counter']}")
    if stance.get('teamDebuffResist'):
      does.append(f"debuffs on the team are {stance['teamDebuffResist']:g}% weaker")
    if stance.get('stopsTicks'):
      does.append("Burn and Bleed don't hurt them")
    parts.append(f"enters the {stance['name']} stance 🛡️{turnsText(turns)}: {', '.join(does)}")

  # SSR Hazi's Abandonment: Rage (a buff, a Barrier, only the "counter" move, and every attack on them gets hit back, hitBacks),
  # and every enemy holds a Grudge
  if params.get('rage'):
    rage = params['rage']
    addStatus(discordID, side, actor, "Rage", turns=turns, addStacks=0, stats=dict(rage.get('buff', {})), atkPerDebuff=rage.get('atkPerDebuff'),
              onlyMove=rage.get('counter'), counterAll=rage.get('counter'), countered=[])
    if rage.get('barrier'):
      addStatus(discordID, side, actor, "Rage Barrier", turns=turns, addStacks=0, barrier=rage['barrier'])
    parts.append(f"flies into a Rage 😡{turnsText(turns)}: {formatStats(rage.get('buff', {}))}, +{rage.get('atkPerDebuff', 0):g}% ATK for every "
                 f"debuff on him, a {rage.get('barrier', 0)} HP Barrier, only {rage.get('counter')} and every attack on him gets hit back")
    foeSide = otherSide(side)
    foes = aliveUnits(discordID, foeSide)
    for foe in foes:
      addStatus(discordID, foeSide, foe, "Grudge", turns=rage.get('grudgeTurns', 1), addStacks=0, grudgeAgainst=actor,
                grudgeDebuff=battleStats[discordID][side][actor].get('grudgeDebuff'))
    if foes:
      parts.append(f"Grudge on {groupName(discordID, foeSide, foes)}{turnsText(rage.get('grudgeTurns', 1))}")

  # SSR Sam's Take that Chance: the rest of the team's turn is skipped and the other side goes right now with a buff (nextTurn),
  # once they went the team gets its reward (enemyTurn -> takeThatChance) and starts the next turn from the top
  if params.get('takeChance'):
    chance = params['takeChance']
    foeSide = otherSide(side)
    for foe in aliveUnits(discordID, foeSide):
      applyStatChange(discordID, foeSide, foe, move['ability'], chance['enemyBuff'], 0, 'buff')
    info['chance'], info['endTeamTurn'] = (side, actor, chance), True
    parts.append(f"the enemies get {formatStats(chance['enemyBuff'])} and take their turn right now 🎲")

  # Option I: gain stacks (Accelerated, Baller, Considering)
  if 'I' in letters and 'stacks' in params:
    stack = params['stacks']
    status = addStatus(discordID, side, actor, stack['name'], turns=stack.get('turns'), addStacks=stack.get('add', 1),
                       maxStacks=stack.get('max'), stackLabel=True, perStack=stack.get('perStack'),
                       resetOnOtherMove=stack.get('resetOnOtherMove'), loseStackWhenHit=stack.get('loseStackWhenHit'))
    parts.append(f"{stack['name']} x{status['stacks']}")

  # Option N: Interrupt status (Interfere / Nervous)
  if 'N' in letters and 'interrupt' in params:
    guard = params['interrupt']
    chance = guard.get('chance', 50)
    addStatus(discordID, side, actor, guard['name'], turns=guard.get('turns'), addStacks=0, interruptChance=chance,
              guardsAllies=guard.get('guardsAllies'), counter=guard.get('counter'))
    protects = "the team" if guard.get('guardsAllies') else "self"
    parts.append(f"{guard['name']} is up ({chance}% to stop the next attack on {protects})")

  # SR Binktop's Antivirus Shield: a buff and Parry for himself (every attack that lands on him gets countered)
  if params.get('parry'):
    parry = params['parry']
    if parry.get('buff'):
      applyStatChange(discordID, side, actor, move['ability'], parry['buff'], turns, 'buff')
      parts.append(f"{formatStats(parry['buff'])}{turnsText(turns)}")
    addStatus(discordID, side, actor, "Parry", turns=turns, addStacks=0, counterOnHit=parry['counter'])
    parts.append(f"ready to parry with {parry['counter']}")
  # ...and with SSR Hazi's Retribution ("defend"): the teammate picked with Option G is defended (single target attacks on them hit
  # the user instead, defenderFor)
  if params.get('parry') or params.get('defend'):
    for defended in friendlyTargets(discordID, side, actor, letters, chosenTarget, params):
      if defended != actor:
        addStatus(discordID, side, defended, "Defended", turns=turns, addStacks=0, defendedBy=actor)
        parts.append(f"defending **{displayName(discordID, side, defended)}**")

  # SR Binktop's Annihilating Slash: Channeling skips his next "skipTurns" turns, getting hit cancels it so he can act again (afterHit),
  # and if it runs out the slash goes off on the enemy picked with Option F (endRound -> releaseChannel)
  if params.get('channel'):
    channel = params['channel']
    skipTurns = channel.get('skipTurns', 1)
    # +1 like Sleep (Option K): the round he uses it counts too, then it runs out at the end of his last skipped turn
    addStatus(discordID, side, actor, "Channeling", turns=skipTurns + 1, addStacks=0, skipTurn=True, breaksOnHit=True,
              skipText=("⚡", "is channeling"), release=dict(channel, ability=move['ability'], target=chosenTarget))
    parts.append(f"started Channeling ⚡ (skips their next {skipTurns} turn{'' if skipTurns == 1 else 's'}, getting hit cancels it)")

  # the Teniente's Code of Honour: he challenges 1 unit of the other side (the same one again while a duel is on), they both get
  # the "duel" buff for "turns" and his single target attacks only go at them for the rest of this turn (hostileTargets)
  if params.get('duel'):
    foeSide = otherSide(side)
    foes = aliveUnits(discordID, foeSide)
    rival = duelTarget(discordID, side, actor) or (chosenTarget if chosenTarget in foes else random.choice(foes) if foes else None)
    if rival:
      for unitSide, unit in ((side, actor), (foeSide, rival)):
        applyStatChange(discordID, unitSide, unit, move['ability'], params['duel'], turns, 'buff', params.get('buffName'))
      addStatus(discordID, side, actor, "Dueling", turns=0, addStacks=0, duelTarget=rival)
      parts.append(f"challenged **{displayName(discordID, foeSide, rival)}** to a duel ⚔️ ({formatStats(params['duel'])} for both"
                   f"{turnsText(turns)}, he only attacks them this turn)")

  # the Teniente's Riposte: for "turns", every hit that lands on him costs the attacker flat damage + a % of their own max hp (hostileMove)
  # (used in the enemy turn, 1 turn lasts through the party's next turn and his own next turn)
  if params.get('riposte'):
    addStatus(discordID, side, actor, "Riposte", turns=turns, addStacks=0, ripostePercent=params['riposte'],
              riposteFlat=params.get('riposteFlat', 0))
    parts.append(f"takes a defensive stance 🤺 (until the end of his next turn, every hit on him costs the attacker "
                 f"{params.get('riposteFlat', 0):g} + {params['riposte']:g}% of their max HP)")

  # Option P: Martyrdom, every hit taken gives the attacker a Doom Mark and they explode if you get knocked out
  if 'P' in letters and params.get('doom') == 'martyrdom':
    perMark = round(battleStats[discordID][side][actor]['attack'] * params.get('explodePower', 150) / 100)
    addStatus(discordID, side, actor, "Martyrdom", turns=turns, addStacks=0, doomOnHit=True, explodePerMark=perMark)
    parts.append("every hit taken gives the attacker a Doom Mark")

  # Option J: Rewind
  if 'J' in letters:
    parts.append(rewindTeam(discordID, side, actor))

  # Option M on your own side (Regeneration) or on the field (Void Spot)
  lingering = params.get('lingering') if 'M' in letters else None
  if lingering and lingering['name'] == "Void Spot":
    info['voidSpot'] = {"owner": (side, actor), "turns": lingering.get('turns', 3), "power": 0,
                        "growPerTurn": lingering.get('growPerTurn', 100), "growPerRanged": lingering.get('growPerRanged', 50)}
    parts.append(f"a Void Spot opened 🌀 (ranged attacks miss, it bursts in {lingering.get('turns', 3)} turns)")
  elif lingering and lingering.get('heal'):
    targets = friendlyTargets(discordID, side, actor, letters, chosenTarget)
    # SSR AJ's Rooted in the Earth: a teammate below "below"% hp heals "heal"% of their max hp right away instead
    rescue = params.get('rescue')
    rescued = [target for target in targets if rescue and battleStats[discordID][side][target]['ehp'] < maxHP(discordID, side, target) * rescue['below'] / 100]
    for target in rescued:
      healed = healUnit(discordID, side, target, maxHP(discordID, side, target) * rescue['heal'] / 100)
      parts.append(f"**{displayName(discordID, side, target)}** healed {healed} HP right away")
    targets = [target for target in targets if target not in rescued]
    for target in targets:
      addLingering(discordID, side, target, lingering)
    if targets:
      parts.append(f"{lingering['name']} for {groupName(discordID, side, targets, actor)}{turnsText(lingering.get('turns', 1))}")

  # SSR AJ's Rooted in the Earth: Thorns, part of the damage of every hit that lands on them goes back at the attacker (hostileMove)
  if params.get('thorns'):
    thorns = params['thorns']
    targets = friendlyTargets(discordID, side, actor, letters, chosenTarget)
    for target in targets:
      addStatus(discordID, side, target, "Thorns", turns=thorns.get('turns', 1), addStacks=0, reflectPercent=thorns['percent'])
    parts.append(f"Thorns on {groupName(discordID, side, targets, actor)} ({thorns['percent']:g}% of every hit goes back){turnsText(thorns.get('turns', 1))}")

  # SSR AJ's Vim and Vigor: for "turns", that % of the damage the user takes heals their teammates instead (shieldDamage)
  if params.get('shareDamage'):
    addStatus(discordID, side, actor, move['ability'], turns=turns, addStacks=0, shareDamage=params['shareDamage'])
    parts.append(f"{params['shareDamage']:g}% of the damage they take heals the rest of the team instead{turnsText(turns)}")

  # SSR Steven's Ragebait: dealDamage counts the hp he loses while it lasts, endRound turns that into an attack buff
  if params.get('hurtToAttack'):
    addStatus(discordID, side, actor, move['ability'], turns=turns, addStacks=0, hpLost=0, attackTurns=params['hurtToAttack'])

  # everything aimed at the other side
  if hostile:
    hostileMove(discordID, move, letters, params, chosenTarget)

  return bool(params.get('extraTurn'))

def hostileMove(discordID, move, letters, params, chosenTarget):
  # Options A (damage), E (debuffs), M (Burn / Bleed) and P (Doom Marks) on 1 enemy (F) or all of them (B)
  side, actor = move['side'], move['actor']
  foeSide = otherSide(side)
  parts = move['parts']
  info = battleInfo[discordID]
  turns = params.get('turns', 1)

  # SR Freeman's Nervous (Option N) can stop the whole attack before it happens
  if 'A' in letters and tryNervousInterrupt(discordID, move):
    return

  targets = hostileTargets(discordID, side, actor, letters, chosenTarget)
  if not targets:
    parts.append("but there was nobody to hit")
    return
  # SR Binktop's Antivirus Shield and taunting enemies (Addonshield's Draw Attack) take single target attacks for their teammates
  if 'B' not in letters:
    targets = [defenderFor(discordID, foeSide, target, parts) for target in targets]
  move['targets'] = list(targets)

  if params.get('repeatDamage'):
    repeatDamage(discordID, side, parts)  # SSR Steven's Reopen Old Wounds

  # R Max's Brick Eating: the first attack after it misses no matter what
  full = next((effect for effect in getEffects(discordID, side, actor) if effect.get('sureMiss')), None) if 'A' in letters else None
  if full:
    removeEffect(discordID, full)
    parts.append(f"missed {groupName(discordID, foeSide, targets)} ({full['name']} 🧱)")
    move.setdefault('missed', []).extend((target, 1, 0) for target in targets)
    return

  # Option I: HIYAAAHHH! turns its stacks into extra damage (this is the "extra parameter" for Option A)
  bonus, flatBonus = 0, 0
  if 'I' in letters and 'consumeStacks' in params:
    consume = params['consumeStacks']
    count = stackCount(discordID, side, actor, consume['name'])
    removeStatus(discordID, side, actor, consume['name'])
    if 'flatPerStack' in consume:
      flatBonus = count * consume['flatPerStack']  # flat damage for each stack
      gained = f"+{flatBonus:g} damage"
    else:
      bonus = count * consume.get('bonusPerStack', 10)  # % damage for each stack
      gained = f"+{bonus:g}% damage"
    parts.append(f"cashed in {count} {consume['name']} for {gained}" if count else f"no {consume['name']} stacks to cash in")

  rollsToHit = 'A' in letters or 'accuracy' in params
  lingering = params.get('lingering') if 'M' in letters else None
  if lingering and (lingering.get('heal') or lingering['name'] == "Void Spot"):
    lingering = None  # those were already handled on your own side
  baseDebuff = {code: -amount for code, amount in params.get('debuff', {}).items()}
  debuffed, lingered, lostWill, finished = [], [], [], []
  totalDealt = 0
  missed = False  # an accuracy miss or an evade (R Freeman2's Charging Tackle hurts him then)

  # "hits": every target gets attacked that many times, each hit rolls to hit on its own (SR Binktop's Viruslash)
  for hit, target in enumerate([target for target in targets for _ in range(params.get('hits', 1))]):
    if not isAlive(discordID, side, actor):
      break  # the attacker went down mid move (Doom Marks exploding, counter attacks)
    if not isAlive(discordID, foeSide, target):
      continue
    targetName = f"**{displayName(discordID, foeSide, target)}**"

    # SSR Trey's Void Spot swallows every ranged attack and grows stronger
    if params.get('ranged') and info['voidSpot']:
      info['voidSpot']['power'] += info['voidSpot']['growPerRanged']
      parts.append(f"the Void Spot swallowed the attack on {targetName} (+{info['voidSpot']['growPerRanged']}% power)")
      continue

    if rollsToHit:
      # "eachHit" (the Courtyard Droll's Bull Penis Cane): every hit has its own chance to land
      eachHit = params.get('eachHit')
      attackCheck = accEvaCheck(discordID, side, actor, target, dict(params, **eachHit[hit % len(eachHit)]) if eachHit else params)
      if attackCheck:
        parts.append(f"missed {targetName}" if attackCheck == 1 else f"{targetName} evaded")
        missed = True
        # achievements: the misses, and the damage the team's evaded attacks would have done (Missed me ;))
        would = computeDamage(discordID, side, actor, foeSide, target, params, bonus, flatBonus)[0] if attackCheck == 2 and side == 'players' and 'A' in letters else 0
        move.setdefault('missed', []).append((target, attackCheck, would))
        dodge = item_helper.dodged(discordID, foeSide, target) if attackCheck == 2 else ""  # the Agent Badge
        if dodge:
          parts.append(dodge)
        continue

    if 'A' in letters:
      # SR Noah's Defense Lawyer: a target that can't take damage ignores the whole hit
      if isDamageImmune(discordID, foeSide, target):
        parts.append(f"{targetName} is protected and takes no damage")
        continue
      # R Noah's Interfere (Option N) can cancel a hit aimed at them
      if tryInterfere(discordID, foeSide, target, parts):
        continue
      # SSR Scottie's Martyrdom (Option P): hitting a martyr gives the attacker a Doom Mark
      # (added before the damage so it still counts if this hit knocks Scottie out)
      markedAttacker = False
      if any(effect.get('doomOnHit') for effect in getEffects(discordID, foeSide, target)):
        addStatus(discordID, side, actor, "Doom Mark", addStacks=1, stackLabel=True)
        markedAttacker = True
      damage, note = computeDamage(discordID, side, actor, foeSide, target, params, bonus, flatBonus)
      boost, extra = move.get('boost', 1) * item_helper.basicAttackBoost(discordID, side, actor, move['ability']), ""  # SSR Casey's Refrain
      # SSR Casey's Music Box: more damage if the target has a debuff on that stat
      for code, percent in params.get('bonusVsDebuffed', {}).items():
        if any(effect['kind'] == 'debuff' and effect['stats'].get(code, 0) < 0 for effect in getEffects(discordID, foeSide, target)):
          boost *= 1 + percent / 100
          extra += f" (+{percent:g}% from the {statNames[code]} debuff)"
      # SSR Hazi's Retaliatory Slash: more damage on a target with a Grudge
      if params.get('vsGrudge') and findEffect(discordID, foeSide, target, "Grudge", 'status'):
        boost *= params['vsGrudge']
        extra += f" (x{params['vsGrudge']:g} Grudge)"
      damage = max(1, round(damage * boost))
      damage, crit = item_helper.criticalHit(discordID, side, actor, damage)  # crit_chance items (Lucky Coin), SSR Casey's critical chance
      # ...and the damage he stored with Retribution goes on top, once
      stored = findEffect(discordID, side, actor, "Stored Rage", 'status') if params.get('usesStoredRage') else None
      if stored:
        removeEffect(discordID, stored)
        damage += stored['stacks']
        crit += f" (+{stored['stacks']} stored Rage)"
      guards = [effect for effect in getEffects(discordID, foeSide, target) if effect.get('breakCounter')]  # SSR Hazi's Barriers (hitBacks)
      thorns = next((effect for effect in getEffects(discordID, foeSide, target) if effect.get('reflectPercent')), None)  # SSR AJ's Thorns
      notes = []
      before = {effect['name'] for effect in getEffects(discordID, foeSide, target)}  # achievements: what was on it if it goes down
      dealt = dealDamage(discordID, foeSide, target, damage, notes=notes)
      totalDealt += dealt
      recordDamage(discordID, side, target, dealt)
      move.setdefault('landed', []).append((target, damage))
      if not isAlive(discordID, foeSide, target):
        move.setdefault('kills', []).append((target, before))
      parts.append(f"{note}hit {targetName} for {damage}{extra}{crit}{noteText(notes)}")
      if markedAttacker:
        parts.append(f"**{displayName(discordID, side, actor)}** got a Doom Mark")
      afterHit(discordID, foeSide, target, letters, params, parts)
      itemText = item_helper.hitLanded(discordID, side, actor, move['ability'], foeSide, target)  # on-hit items (Knife Noir)
      if itemText:
        parts.append(itemText)
      # SR Binktop's Parry: an attack that lands on him gets countered once this move is in the log (optionChecks)
      parry = next((effect for effect in getEffects(discordID, foeSide, target) if effect.get('counterOnHit')), None)
      counter = (foeSide, target, parry['counterOnHit'], actor) if parry else None
      if counter and isAlive(discordID, foeSide, target) and counter not in move.get('counters', []):
        move.setdefault('counters', []).append(counter)
        parts.append(f"{targetName} {parry.get('counterText', 'parries')}! ⚔️")
      # the Teniente's Riposte: every hit that lands on him costs the attacker flat damage + a % of their own max hp
      riposte = next((effect for effect in getEffects(discordID, foeSide, target) if effect.get('ripostePercent')), None)
      if riposte:
        hurt = computeDamage(discordID, foeSide, target, side, actor, {"percentMaxHP": riposte['ripostePercent']},
                             flatBonus=riposte['riposteFlat'])[0]
        took = dealDamage(discordID, side, actor, hurt)
        if side == 'players':
          info['track']['riposteTaken'] += took  # achievements (Flesh wound)
        parts.append(f"{targetName} ripostes! 🤺 **{displayName(discordID, side, actor)}** took {took}")
      # SSR Hazi: the enemy that hit him holds a Grudge, and Rage / a broken Barrier hit back once this move is in the log (optionChecks)
      grudge = holdGrudge(discordID, foeSide, target, side, actor)
      if grudge:
        parts.append(grudge)
      for counter in hitBacks(discordID, foeSide, target, actor, guards):
        if counter not in move.get('counters', []):
          move.setdefault('counters', []).append(counter)
          parts.append(f"**{displayName(discordID, foeSide, counter[1])}** retaliates! ⚔️")
      # SSR AJ's Thorns: part of the hit goes back at the attacker
      back = round(damage * thorns['reflectPercent'] / 100) if thorns and isAlive(discordID, side, actor) else 0
      if back > 0:
        parts.append(f"{targetName}'s Thorns hurt **{displayName(discordID, side, actor)}** for {dealDamage(discordID, side, actor, back)}")
      # SSR AJ's Lifespear: a hit that lands gives the user Lifeforce (endRound heals their teammate with the lowest % of hp)
      if params.get('lifeforce'):
        life = params['lifeforce']
        addStatus(discordID, side, actor, life['name'], turns=life.get('turns', 1), addStacks=0, healLowest=life['percent'])
        parts.append(f"{life['name']} 💚{turnsText(life.get('turns', 1))}")

    if not isAlive(discordID, foeSide, target):
      continue
    # with "hits" the debuffs / lingering / Nihilism below only land once per target
    if target in finished:
      continue
    finished.append(target)

    if 'E' in letters:
      stats = dict(baseDebuff)
      if 'P' in letters and params.get('doom') == 'dread':
        # Existential Dread is stronger for every Doom Mark the enemy has, then the marks get used up
        marks = stackCount(discordID, foeSide, target, "Doom Mark")
        for code, amount in params.get('perMark', {}).items():
          stats[code] = stats.get(code, 0) - amount * marks
        removeStatus(discordID, foeSide, target, "Doom Mark")
        if applyStatChange(discordID, foeSide, target, move['ability'], stats, turns, 'debuff', params.get('debuffName')):
          parts.append(f"{formatStats(stats)} on {targetName}{turnsText(turns)}")
        else:
          parts.append(f"{targetName} can't be debuffed")
      elif applyStatChange(discordID, foeSide, target, params.get('debuffSource', move['ability']), stats, turns, 'debuff', params.get('debuffName')):
        debuffed.append(target)
      else:
        parts.append(f"{targetName} can't be debuffed")

    # foeBuff (SSR Steven's Wrathful Swipe): the enemy that was hit gets a buff out of it too
    if params.get('foeBuff'):
      applyStatChange(discordID, foeSide, target, move['ability'], params['foeBuff'], turns, 'buff', params.get('buffName'))
      parts.append(f"{formatStats(params['foeBuff'])} on {targetName}{turnsText(turns)}")

    if lingering:
      # "maxStacks" (the Hegemonic Brute's Unforeseen Bite): no more of it on someone who already has that many stacks
      stacks = sum(1 for effect in getEffects(discordID, foeSide, target) if effect['kind'] == 'dot' and effect['name'] == lingering['name'])
      if isDebuffImmune(discordID, foeSide, target) or isImmuneTo(discordID, foeSide, target, lingering['name']):
        parts.append(f"{targetName} is immune to {lingering['name']}")
      elif lingering.get('maxStacks') and stacks >= lingering['maxStacks']:
        parts.append(f"{targetName} can't get more {lingering['name']}")
      else:
        for _ in range(lingering.get('stacks', 1)):
          addLingering(discordID, foeSide, target, lingering)
        lingered.append(target)

    if 'P' in letters and params.get('doom') == 'nihilism':
      addStatus(discordID, foeSide, target, "Nihilism", turns=turns, addStacks=0)
      lostWill.append(target)

  if debuffed:
    label = f"{params['debuffName']} " if params.get('debuffName') else ""
    parts.append(f"{label}{formatStats(baseDebuff)} on {groupName(discordID, foeSide, debuffed)}{turnsText(turns)}")
  if lingered:
    stacks = f" x{lingering['stacks']}" if lingering.get('stacks', 1) > 1 else ""
    parts.append(f"{lingering['name']}{stacks} on {groupName(discordID, foeSide, lingered)}{turnsText(lingering.get('turns', 1))}")
  if lostWill:
    parts.append(f"{groupName(discordID, foeSide, lostWill)} lost all will to fight{turnsText(turns)}")

  # R Freeman2's Charging Tackle: missing hurts the user instead (like the other hp costs it can't knock them out)
  if params.get('missSelfDamage') and missed and not totalDealt and isAlive(discordID, side, actor):
    parts.append(f"took {payHP(discordID, side, actor, params['missSelfDamage'])} damage from the miss")

  # SMASH!: the damage dealt comes out of the user's hp too
  if params.get('recoil') and totalDealt:
    parts.append(f"took {payHP(discordID, side, actor, totalDealt * params['recoil'] / 100)} recoil damage")

  # John's Pop-O-Matic Vrillyhoo Hammer: the damage dealt heals the user
  if params.get('lifesteal') and totalDealt and isAlive(discordID, side, actor):
    parts.append(f"healed {healUnit(discordID, side, actor, totalDealt * params['lifesteal'] / 100)} HP")

def recordDamage(discordID, side, target, amount):
  # remembers the damage the team's moves do to the enemies each round (for Reopen Old Wounds)
  if side == 'players' and amount:
    info = battleInfo[discordID]
    info['damageDone'].setdefault(info['round'], []).append((target, amount))

def shuffleTeam(discordID):
  # Jade's Spatial Shuffle: the party gets a new random turn order (the embed and the battle picture show it in that order too)
  order = turnOrder[discordID]
  team = order[:order.index("0")]
  standing = aliveUnits(discordID, 'players')
  if len(standing) < 2:
    return "but there was nobody to shuffle"
  shuffled = team
  while [unit for unit in shuffled if unit in standing] == standing:  # until the order really is a different one
    shuffled = random.sample(team, len(team))
  order[:len(team)] = shuffled  # (changed in place because nextTurn is in the middle of using it)
  battleStats[discordID]['players'] = {unit: battleStats[discordID]['players'][unit] for unit in shuffled}
  return "the new order is " + " > ".join(f"**{displayName(discordID, 'players', unit)}**" for unit in shuffled if unit in standing)

def repeatDamage(discordID, side, parts):
  # SSR Steven's Reopen Old Wounds: all the damage of last round hits the same enemies again (the same numbers, nothing else)
  foeSide = otherSide(side)
  info = battleInfo[discordID]
  wounds = {}
  for target, amount in info['damageDone'].get(info['round'] - 1, []):
    wounds.setdefault(target, []).append(amount)
  reopened = []
  for target, amounts in wounds.items():
    if isAlive(discordID, foeSide, target):
      dealt = dealDamage(discordID, foeSide, target, sum(amounts))
      reopened.append(f"reopened {len(amounts)} wound{'' if len(amounts) == 1 else 's'} on **{displayName(discordID, foeSide, target)}** for {dealt}")
  parts.extend(reopened or ["there were no wounds from last turn to reopen"])

def afterHit(discordID, targetSide, target, letters, params, parts):
  # Things that happen once a hit lands
  if not isAlive(discordID, targetSide, target):
    return
  targetName = f"**{displayName(discordID, targetSide, target)}**"
  # R Stephen's Baller stacks (Option I) go down by 1 every time he gets hit
  for effect in getEffects(discordID, targetSide, target):
    if effect.get('loseStackWhenHit'):
      effect['stacks'] -= 1
      if effect['stacks'] <= 0:
        removeEffect(discordID, effect)
        parts.append(f"{targetName} lost their last {effect['name']} stack")
      else:
        parts.append(f"{targetName} lost a {effect['name']} stack")
  # SSR Scottie's Fated Strike (Option P): every 2nd hit on the same enemy gives it a Doom Mark
  if 'P' in letters and params.get('doom') == 'fatedStrike':
    fated = addStatus(discordID, targetSide, target, "Fated", addStacks=1, stackLabel=True)
    if fated['stacks'] >= 2:
      removeEffect(discordID, fated)
      mark = addStatus(discordID, targetSide, target, "Doom Mark", addStacks=1, stackLabel=True)
      parts.append(f"Doom Mark on {targetName} (x{mark['stacks']})")
  # R Freeman2's Charging Tackle, the Draconian Dignitary's Cue Whack: a hit that lands Stuns the target, so it skips its turn
  if params.get('stun') and isDebuffImmune(discordID, targetSide, target):
    parts.append(f"{targetName} is immune to being Stunned")
  elif params.get('stun'):
    addStatus(discordID, targetSide, target, "Stunned", turns=params['stun'], addStacks=0, skipTurn=True, skipText=("💫", "is stunned"))
    parts.append(f"{targetName} is Stunned 💫{turnsText(params['stun'])}")
  # SSR Sam's Cranial Cutter: a stack of a status that can make the target too confused to act on its turn (enemyTurn)
  confuse = params.get('confuse')
  if confuse and isDebuffImmune(discordID, targetSide, target):
    parts.append(f"{targetName} is immune to {confuse['name']}")
  elif confuse:
    status = addStatus(discordID, targetSide, target, confuse['name'], turns=confuse.get('turns', 1), addStacks=1, maxStacks=confuse.get('max'),
                       stackLabel=True, confuseChance=confuse['chance'])
    parts.append(f"{confuse['name']} x{status['stacks']} on {targetName}{turnsText(confuse.get('turns', 1))}")
  # Dave's 1/2Sword Swipe: Freeze stacks, enough of them and the target is Frozen, so it skips its next turn
  if params.get('freeze'):
    parts.append(applyFreeze(discordID, targetSide, target, params['freeze']))
  # SR Binktop's Code Rot: every hit that lands has a chance to debuff the target (it refreshes instead of stacking)
  hitDebuff = params.get('hitDebuff')
  if hitDebuff and random.randint(1, 100) <= hitDebuff.get('chance', 100):
    stats = {code: -amount for code, amount in hitDebuff['debuff'].items()}
    hitTurns = hitDebuff.get('turns', 1)
    if applyStatChange(discordID, targetSide, target, hitDebuff['name'], stats, hitTurns, 'debuff', hitDebuff['name']):
      parts.append(f"{hitDebuff['name']} on {targetName} ({formatStats(stats)}){turnsText(hitTurns)}")
  # SR Binktop's Channeling: getting hit cancels it completely
  for effect in getEffects(discordID, targetSide, target):
    if effect.get('breaksOnHit'):
      removeEffect(discordID, effect)
      parts.append(f"{targetName}'s {effect['name']} was broken")

def applyFreeze(discordID, side, unit, freeze):
  # 1 stack of Freeze, enough of them turn into Frozen. Returns the text for the log
  name = f"**{displayName(discordID, side, unit)}**"
  if isDebuffImmune(discordID, side, unit):
    return f"{name} is immune to Freeze"
  status = addStatus(discordID, side, unit, "Freeze", turns=freeze['turns'], stackLabel=True)
  if status['stacks'] < freeze['frozenAt']:
    return f"Freeze x{status['stacks']} on {name}{turnsText(freeze['turns'])}"
  removeEffect(discordID, status)
  frozen = addStatus(discordID, side, unit, "Frozen", turns=1, addStacks=0, skipTurn=True, skipText=("⚙️", "is frozen in time"))
  if battleInfo[discordID]['phase'] == 'players':
    frozen['fresh'] = True  # they already used this turn, so it counts for their next one
  return f"{name} is Frozen ⚙️{turnsText(1)}"

def rememberEnemies(discordID, side):
  # Dave (enemyNegates): how the enemies are before a move of the party, None when nobody can negate it
  negator = next((enemy for enemy in aliveUnits(discordID, 'enemies') if battleStats[discordID]['enemies'][enemy].get('negates')), None)
  if side != 'players' or not negator:
    return None
  info = battleInfo[discordID]
  return {
    "negator": negator,
    "stats": copy.deepcopy(battleStats[discordID]['enemies']),
    "effects": copy.deepcopy([effect for effect in battleEffects[discordID] if effect['side'] == 'enemies']),
    "info": {key: list(info[key]) for key in ('pending', 'summonsDue', 'blastsDue', 'rewindsDue', 'fallen')},
    "damageDone": list(info['damageDone'].get(info['round'], [])),
  }

def negateAttack(discordID, actor, before):
  # Dave (enemyNegates): if the move did too much damage to 1 of the enemies, they all go back to how they were before it and the user
  # gets Freeze. Returns the text for the log, None when the move counts
  enemies, info = battleStats[discordID]['enemies'], battleInfo[discordID]
  if not before or not isAlive(discordID, 'players', actor):
    return None
  negates = before['stats'][before['negator']]['negates']
  if not any(enemies[unit].get('tookThisTurn', 0) - old.get('tookThisTurn', 0) >= negates['damage'] for unit, old in before['stats'].items()):
    return None
  for unit, old in before['stats'].items():
    enemies[unit].clear()
    enemies[unit].update(old)
  battleEffects[discordID] = [effect for effect in battleEffects[discordID] if effect['side'] != 'enemies'] + before['effects']
  info.update(before['info'])
  info['damageDone'][info['round']] = before['damageDone']
  return f"⏪ **{displayName(discordID, 'enemies', before['negator'])}** negates it, nothing happened! {applyFreeze(discordID, 'players', actor, negates['freeze'])}"

def accEvaCheck(discordID, side, attacker, target, params=None):
  # returns 1 of 3 things, 0 = Hit, 1 = Miss, 2 = Evade
  params = params or {}
  targetSide = otherSide(side)
  if item_helper.allHitsLand(discordID):
    return 0  # the Magic Cueball: every attack lands, the team's and the enemies'
  # "sureHit" moves, Rose (Foresight) and Motionless targets (Nihilism) always hit
  if params.get('sureHit') or battleStats[discordID][side][attacker].get('foresight') or any(effect.get('sureHitAgainst') for effect in getEffects(discordID, targetSide, target)):
    return 0
  # Committed attackers (R Jaiden's Commitment) ignore accuracy, evasion and their buffs / debuffs, but a move's own
  # hit chance ("accuracy" in the move, like Charging Tackle's 45%) is still rolled
  if any(effect.get('sureHits') for effect in getEffects(discordID, side, attacker)):
    return 1 if 'accuracy' in params and random.randint(1, 100) > params['accuracy'] else 0
  # accuracy check ("accuracy" in the move replaces the user's accuracy, like Cheesy Fries 70%)
  accuracy = params.get('accuracy', battleStats[discordID][side][attacker]['accuracy']) + statModifier(discordID, side, attacker, 'DD') \
             + grudgePenalty(discordID, side, attacker, target, 'DD')  # SSR Hazi's Grudge
  if random.randint(1, 100) > accuracy:
    return 1
  # evasion check
  if random.randint(1, 100) <= evasionStat(discordID, targetSide, target):
    return 2
  return 0

def computeDamage(discordID, attackerSide, attacker, targetSide, target, params, bonus=0, flatBonus=0):
  # Option A: attack stat (or flat / % hp / dice) -> attack buffs (BB) + bonus % -> + flatBonus -> target's defense buffs (CC)
  # Returns (damage, text for the log like "rolled a 4 ")
  note = ""
  scales = True  # % hp damage doesn't get stronger with attack buffs
  if 'percentMaxHP' in params:
    base = maxHP(discordID, targetSide, target) * params['percentMaxHP'] / 100
    scales = False
  elif 'percentCurrentHP' in params:
    base = battleStats[discordID][targetSide][target]['ehp'] * params['percentCurrentHP'] / 100
    scales = False
  elif 'dice' in params:
    sides, perPip = params['dice']
    pips = random.randint(1, sides)
    base = pips * perPip
    note = f"rolled a {pips} and "
  elif 'trueHP' in params:
    # Rose's Quill of Echidna: does the same share of their hp as it would if they had no battle hp from defense
    stats = battleStats[discordID][targetSide][target]
    base = params['trueHP'] * stats['maxEhp'] / (stats['maxEhp'] - stats.get('defenseHP', 0))
    scales = False
    note = f"{params['trueHP']:g} true damage, "
  elif 'damage' in params:
    base = params['damage']
  else:
    base = battleStats[discordID][attackerSide][attacker]['attack'] * params.get('power', 100) / 100
  if scales:
    base *= max(0, 1 + (statModifier(discordID, attackerSide, attacker, 'BB') + bonus + grudgePenalty(discordID, attackerSide, attacker, target, 'BB')) / 100)
  base += flatBonus  # flat extra damage (HIYAAAHHH! stacks), attack buffs don't change it but the target's defense does
  # a % of the target's current hp on top (SR Freeman's Shoot), attack buffs don't change it either
  base += battleStats[discordID][targetSide][target]['ehp'] * params.get('plusPercentCurrentHP', 0) / 100
  base += maxHP(discordID, targetSide, target) * params.get('plusPercentMaxHP', 0) / 100  # the Hegemonic Brute's Unforeseen Bite
  if not params.get('trueDamage'):
    base *= damageTakenMultiplier(discordID, targetSide, target)
  return max(1, round(base)), note

def hostileTargets(discordID, side, actor, letters, chosenTarget):
  # B = every enemy, otherwise the picked target (F), or one gets picked for you
  foeSide = otherSide(side)
  foes = aliveUnits(discordID, foeSide)
  if not foes:
    return []
  if 'B' in letters:
    return foes
  if chosenTarget in foes:
    return [chosenTarget]
  # the Teniente's Code of Honour: while he is in a duel he only attacks the one he challenged
  rival = duelTarget(discordID, side, actor)
  if rival:
    return [rival]
  if side == 'enemies':
    # enemy AI: taunts (Option L) pull attacks first, then Jack Noir's passive (Option Q), otherwise random
    taunting = [unit for unit in foes if isTaunting(discordID, foeSide, unit)]
    if taunting:
      return [random.choice(taunting)]
    if 'Q' in letters:
      return [min(foes, key=lambda unit: battleStats[discordID][foeSide][unit]['ehp'])]
  return [random.choice(foes)]

def duelTarget(discordID, side, actor):
  # who the unit challenged with Code of Honour (the Teniente), if that duel is still on and they are still standing
  foes = aliveUnits(discordID, otherSide(side))
  return next((effect['duelTarget'] for effect in getEffects(discordID, side, actor) if effect.get('duelTarget') in foes), None)

def friendlyTargets(discordID, side, actor, letters, chosenTarget, params=None):
  # C = whole team, G = picked teammate, otherwise yourself
  params = params or {}
  if 'C' in letters:
    return aliveUnits(discordID, side)
  if 'G' in letters:
    choices = allyChoices(discordID, side, actor, params)
    if chosenTarget in choices:
      return [chosenTarget]
    if choices and (side == 'enemies' or params.get('othersOnly')):
      return [random.choice(choices)]  # (a player only gets here with 1 choice left, there are no buttons then)
    if params.get('othersOnly'):
      return []
  return [actor] if isAlive(discordID, side, actor) else []

def allyChoices(discordID, side, actor, params):
  # who an Option G move can go to: every teammate still standing, "othersOnly" leaves the user out
  # and Refrain (SSR Casey) leaves out the ones who already have it
  return [unit for unit in aliveUnits(discordID, side)
          if not (params.get('othersOnly') and unit == actor)
          and not (params.get('refrain') and findEffect(discordID, side, unit, "Refrain", 'status'))]

def tryNervousInterrupt(discordID, move):
  # SR Freeman's Nervous (Option N): any attack on the team can get interrupted, then Freeman fires his counter (Shoot) back
  side, actor = move['side'], move['actor']
  foeSide = otherSide(side)
  for guardian in aliveUnits(discordID, foeSide):
    for status in getEffects(discordID, foeSide, guardian):
      if not status.get('guardsAllies') or random.randint(1, 100) > status.get('interruptChance', 0):
        continue
      removeEffect(discordID, status)
      move['parts'].append(f"but **{displayName(discordID, foeSide, guardian)}**'s {status['name']} interrupted it! 😰")
      writeMoveLog(discordID, move)
      counter = status.get('counter')
      guardianAbilities = allAbilities[discordID][foeSide][guardian]
      if counter in guardianAbilities and isAlive(discordID, side, actor):
        optionChecks(discordID, foeSide, guardian, counter, guardianAbilities[counter], actor, counter=True)
      return True
  return False

def defenderFor(discordID, side, unit, parts):
  # Who a single target attack aimed at this unit really hits:
  # SR Binktop's Antivirus Shield sends attacks on the teammate he defends to him, and a taunting unit (Option L,
  # like Addonshield's Draw Attack) pulls attacks aimed at the rest of its side (enemy AI already goes for taunters itself)
  for status in getEffects(discordID, side, unit):
    defender = status.get('defendedBy')
    if defender and defender != unit and isAlive(discordID, side, defender):
      parts.append(f"**{displayName(discordID, side, defender)}** took the attack for **{displayName(discordID, side, unit)}**")
      return defender
  if not isTaunting(discordID, side, unit):
    taunter = next((other for other in aliveUnits(discordID, side) if other != unit and isTaunting(discordID, side, other)), None)
    if taunter:
      parts.append(f"**{displayName(discordID, side, taunter)}** drew the attack away from **{displayName(discordID, side, unit)}**")
      return taunter
  return unit

def holdGrudge(discordID, side, unit, foeSide, attacker):
  # SSR Hazi's passive (characterPassives in utils.py): the last unit of the other side to hit him holds a Grudge for "grudgeTurns"
  # (it moves off whoever had one from hitting him before). Returns the text for the log when it is new
  turns = battleStats[discordID][side][unit].get('grudgeTurns')
  if not turns or not isAlive(discordID, side, unit) or not isAlive(discordID, foeSide, attacker):
    return None
  for other in aliveUnits(discordID, foeSide):
    old = findEffect(discordID, foeSide, other, "Grudge", 'status')
    if old and old.get('lastHit') and other != attacker:
      removeEffect(discordID, old)
  old = findEffect(discordID, foeSide, attacker, "Grudge", 'status')
  addStatus(discordID, foeSide, attacker, "Grudge", turns=turns, addStacks=0, lastHit=True, grudgeAgainst=unit,
            grudgeDebuff=battleStats[discordID][side][unit].get('grudgeDebuff'))
  return None if old and old.get('lastHit') else f"**{displayName(discordID, foeSide, attacker)}** holds a Grudge 😠"

def hitBacks(discordID, side, target, attacker, guards):
  # SSR Hazi's counter attacks for a hit that landed on target: Rage hits back the first hit each unit of the other side lands on him
  # every turn, and an attack that broke a Barrier from his Defiance (guards = the target's Barriers before the hit) gets hit back too.
  # Returns [(side, who hits back, move, attacker)] like SR Binktop's Parry, the same one only goes in once per move
  info = battleInfo[discordID]
  counters = []
  rage = next((effect for effect in getEffects(discordID, side, target) if effect.get('counterAll')), None)
  if rage and [info['round'], attacker] not in rage['countered']:
    rage['countered'].append([info['round'], attacker])
    counters.append((side, target, rage['counterAll'], attacker))
  for guard in guards:
    if not any(guard is effect for effect in battleEffects[discordID]):  # that Barrier broke
      counters.append((side, guard['counterBy'], guard['breakCounter'], attacker))
  return [counter for counter in counters if isAlive(discordID, side, counter[1])]

def grudgePenalty(discordID, side, unit, target, code):
  # SSR Hazi's Grudge ("grudgeDebuff" in characterPassives): a unit with a Grudge against him has less of that stat when it goes for him
  return -sum(effect['grudgeDebuff'].get(code, 0) for effect in getEffects(discordID, side, unit)
              if effect.get('grudgeDebuff') and effect.get('grudgeAgainst') == target)

def releaseChannel(discordID, channel):
  # SR Binktop's Annihilating Slash: flat damage + a % of the enemy's max hp (no accuracy roll after all that channeling),
  # on the enemy picked when it was used (or a random one if that enemy is gone), then he is Stunned
  side, unit, release = channel['side'], channel['unit'], channel['release']
  foeSide = otherSide(side)
  foes = aliveUnits(discordID, foeSide)
  name = f"**{displayName(discordID, side, unit)}**"
  if foes:
    target = release['target'] if release.get('target') in foes else random.choice(foes)
    damage = (computeDamage(discordID, side, unit, foeSide, target, {"damage": release.get('damage', 0)})[0]
              + computeDamage(discordID, side, unit, foeSide, target, {"percentMaxHP": release.get('percentMaxHP', 0)})[0])
    before = rememberEnemies(discordID, side)
    dealt = dealDamage(discordID, foeSide, target, damage)
    recordDamage(discordID, side, target, dealt)
    negated = negateAttack(discordID, unit, before)
    addLog(discordID, f"⚡ {name} unleashes **{release['ability']}** on **{displayName(discordID, foeSide, target)}** for {dealt}!")
    if negated:
      addLog(discordID, negated)
  stunTurns = release.get('stunTurns', 1)
  addStatus(discordID, side, unit, "Stunned", turns=stunTurns, addStacks=0, skipTurn=True, skipText=("💫", "is stunned"))
  addLog(discordID, f"💫 {name} is Stunned{turnsText(stunTurns)}")

def tryInterfere(discordID, side, unit, parts):
  # R Noah's Interfere (Option N): chance to cancel a hit aimed at the unit, used up once it works
  for status in getEffects(discordID, side, unit):
    if 'interruptChance' in status and not status.get('guardsAllies'):
      if random.randint(1, 100) <= status['interruptChance']:
        removeEffect(discordID, status)
        parts.append(f"**{displayName(discordID, side, unit)}**'s {status['name']} cancelled the hit!")
        return True
  return False

def clearStacksOnOtherMove(discordID, side, actor, params):
  # Option I: stacks like "Accelerated" are lost as soon as the unit uses a different move
  keep = params.get('stacks', {}).get('name')
  for effect in getEffects(discordID, side, actor):
    if effect.get('resetOnOtherMove') and effect['name'] != keep:
      removeEffect(discordID, effect)

def takeSnapshot(discordID):
  # saved at the start of every round for Rewind
  info = battleInfo[discordID]
  snapshot = {
    "hp": {side: {unit: stats['ehp'] for unit, stats in battleStats[discordID][side].items()} for side in ('players', 'enemies')},
    "effects": copy.deepcopy(battleEffects[discordID]),
  }
  info['snapshots'] = (info['snapshots'] + [snapshot])[-2:]

def rewindTeam(discordID, side, actor):
  # Option J (SSR Abraize Rewind): the team's hp, buffs and debuffs go back to the start of the previous turn
  # (knocked out teammates come back if they were still standing back then)
  snapshots = battleInfo[discordID]['snapshots']
  if not snapshots:
    return "but there was nothing to rewind"
  snapshot = snapshots[0]
  for unit, hp in snapshot['hp'][side].items():
    battleStats[discordID][side][unit]['ehp'] = hp
  oldEffects = [copy.deepcopy(effect) for effect in snapshot['effects'] if effect['side'] == side]
  battleEffects[discordID] = [effect for effect in battleEffects[discordID] if effect['side'] != side] + oldEffects
  clearStacksOnOtherMove(discordID, side, actor, {})
  clampAllHP(discordID)
  if len(snapshots) == 1:
    return "rewound the team to the start of the battle ⏪"
  return "rewound the team to the start of last turn ⏪"


# ============================================================================
# BUFFS / DEBUFFS / STATUSES (everything inside battleEffects)
# ============================================================================

def durationFor(discordID, turns):
  # A turn is a full round. Effects made during the enemy turn start counting next round, otherwise
  # an enemy's "for one turn" would run out before the players ever saw it. 0 = only the rest of this round
  if turns is None:
    return None, False
  if turns <= 0:
    return 1, False
  return turns, battleInfo[discordID]['phase'] == 'enemies'

def getEffects(discordID, side, unit):
  return [effect for effect in battleEffects[discordID] if effect['side'] == side and effect['unit'] == unit]

def findEffect(discordID, side, unit, name, kind=None):
  for effect in battleEffects[discordID]:
    if effect['side'] == side and effect['unit'] == unit and effect['name'] == name and (kind is None or effect['kind'] == kind):
      return effect
  return None

def removeEffect(discordID, effect):
  battleEffects[discordID] = [other for other in battleEffects[discordID] if other is not effect]

def removeStatus(discordID, side, unit, name):
  for effect in getEffects(discordID, side, unit):
    if effect['kind'] == 'status' and effect['name'] == name:
      removeEffect(discordID, effect)

def addStatus(discordID, side, unit, name, turns=None, addStacks=1, maxStacks=None, **props):
  # Named statuses ("Accelerated", "Baller", "Doom Mark", "Asleep", "Taunt"...)
  # Adding one that is already there puts the stacks on top and refreshes how long it lasts
  status = findEffect(discordID, side, unit, name, 'status')
  if status is None:
    status = {"side": side, "unit": unit, "name": name, "kind": "status", "stacks": 0, "turns": None, "fresh": False}
    battleEffects[discordID].append(status)
  status['stacks'] += addStacks
  if maxStacks:
    status['stacks'] = min(status['stacks'], maxStacks)
  if turns is not None:
    status['turns'], status['fresh'] = durationFor(discordID, turns)
  for key, value in props.items():
    if value is not None:
      status[key] = value
  return status

def applyStatChange(discordID, side, unit, source, stats, turns, kind, label=None, resistable=True):
  # Options D / E with the AA-EE stats. Using the same move on the same unit again refreshes it instead of stacking forever
  # Returns False when a debuff got blocked (Universal Stabilizer)
  # resistable = False for the team's own debuffs (costs like Gussy Charge), Mind Palace doesn't make those weaker
  if kind == 'debuff' and isDebuffImmune(discordID, side, unit):
    return False
  # Rose's Foresight: accuracy debuffs never work on her (the rest of the debuff still does)
  if kind == 'debuff' and stats.get('DD', 0) < 0 and battleStats[discordID][side][unit].get('foresight'):
    stats = {code: amount for code, amount in stats.items() if code != 'DD'}
    queueLog(discordID, f"🔮 **{displayName(discordID, side, unit)}**'s Foresight stops the ACC debuff")
    if not stats:
      return False
  if kind == 'debuff' and resistable:
    share = debuffShare(discordID, side, unit)  # SSR Sam's Mind Palace / Branching Pathways
    stats = {code: amount * share for code, amount in stats.items()}
  for effect in getEffects(discordID, side, unit):
    if effect['kind'] == kind and effect['name'] == source:
      removeEffect(discordID, effect)
  duration, fresh = durationFor(discordID, turns)
  battleEffects[discordID].append({"side": side, "unit": unit, "name": source, "kind": kind, "stats": dict(stats),
                                   "turns": duration, "fresh": fresh, "label": label})
  clampHP(discordID, side, unit)
  return True

def isImmuneTo(discordID, side, unit, name):
  # enemies that can't get a lingering effect at all (enemyImmunities in utils.py: the Ogre and the Lich can't Bleed)
  return name in (battleStats[discordID][side][unit].get('immuneTo') or [])

def addLingering(discordID, side, unit, lingering):
  # Option M: Burn / Bleed / Regeneration. Stackable ones get another copy with its own timer, others refresh
  if isImmuneTo(discordID, side, unit, lingering['name']):
    return
  if not lingering.get('stackable'):
    for effect in getEffects(discordID, side, unit):
      if effect['kind'] == 'dot' and effect['name'] == lingering['name']:
        removeEffect(discordID, effect)
  duration, fresh = durationFor(discordID, lingering.get('turns', 1))
  battleEffects[discordID].append({"side": side, "unit": unit, "name": lingering['name'], "kind": "dot",
                                   "percent": lingering.get('percent', 5) * (1 if lingering.get('heal') else debuffShare(discordID, side, unit)),
                                   "heal": bool(lingering.get('heal')),
                                   "turns": duration, "fresh": fresh})

def cleanse(discordID, side, unit):
  # removes debuffs and Burn / Bleed (Universal Stabilizer)
  for effect in getEffects(discordID, side, unit):
    if effect['kind'] == 'debuff' or (effect['kind'] == 'dot' and not effect['heal']):
      removeEffect(discordID, effect)

def reverseDebuffs(discordID, side, unit):
  # SSR Casey's Grand Finale: debuffs become buffs (-20% -> +20%) and Burn / Bleed heal instead, for as long as they had left
  # Returns how many got reversed
  count = 0
  for effect in getEffects(discordID, side, unit):
    if effect['kind'] == 'debuff':
      effect.update(kind='buff', stats={code: -amount for code, amount in effect['stats'].items()})
    elif effect['kind'] == 'dot' and not effect['heal']:
      effect.update(heal=True, name=f"Reversed {effect['name']}")
    else:
      continue
    count += 1
  return count

def debuffShare(discordID, side, unit):
  # SSR Sam: how much of a debuff from the other side still lands on the unit, Mind Palace on it and a teammate's Branching Pathways
  # each take their % off (they multiply). Says in the log what made it weaker
  sources = [effect for effect in getEffects(discordID, side, unit) if effect.get('debuffResist')]
  sources += [effect for ally in aliveUnits(discordID, side) for effect in getEffects(discordID, side, ally) if effect.get('teamDebuffResist')]
  share = 1
  for effect in sources:
    share *= max(0, 1 - (effect.get('debuffResist') or effect['teamDebuffResist']) / 100)
  if sources:
    note = f"🧠 {' and '.join(dict.fromkeys(effect['name'] for effect in sources))} made the debuffs weaker"
    if note not in battleInfo[discordID]['pending']:
      queueLog(discordID, note)
  return share

def ticksStopped(discordID, side, unit):
  # SSR Sam's Branching Pathways: while he is in it, Burn and Bleed don't hurt him. Returns that status or None
  return next((effect for effect in getEffects(discordID, side, unit) if effect.get('stopsTicks')), None)

def takeThatChance(discordID, side, actor, chance):
  # SSR Sam's Take that Chance once the enemies went: every debuff on the team is cleared, their buffs get stronger and they can't be
  # debuffed for "immuneTurns"
  boosted = 0
  for unit in aliveUnits(discordID, side):
    cleanse(discordID, side, unit)
    for effect in getEffects(discordID, side, unit):
      if effect['kind'] == 'buff' or (effect['kind'] == 'status' and effect.get('stats')):
        effect['stats'] = {code: amount * chance['buffMultiplier'] for code, amount in effect['stats'].items()}
        boosted += 1
    addStatus(discordID, side, unit, "Debuff Immune", turns=chance['immuneTurns'], addStacks=0, debuffImmune=True)
  addLog(discordID, f"🎲 **{displayName(discordID, side, actor)}** took that chance! All debuffs on the team were cleared, {boosted} "
                    f"buff{'' if boosted == 1 else 's'} got {chance['buffMultiplier']:g}x stronger and the team can't be debuffed{turnsText(chance['immuneTurns'])}")

def debuffCount(discordID, side, unit):
  # how many different debuffs the unit has, Burn and Bleed count as 1 each (the ones cleanse takes off)
  return len({effect['name'] for effect in getEffects(discordID, side, unit) if effect['kind'] == 'debuff' or (effect['kind'] == 'dot' and not effect['heal'])})

def stackCount(discordID, side, unit, name):
  status = findEffect(discordID, side, unit, name, 'status')
  return status['stacks'] if status else 0

def totalStacks(discordID, side, name):
  return sum(stackCount(discordID, side, unit, name) for unit in aliveUnits(discordID, side))

def isTaunting(discordID, side, unit):
  return any(effect.get('taunt') for effect in getEffects(discordID, side, unit))

def windingUp(discordID, side, unit):
  # the status of a move the unit is winding up (Garry's Mod's "Rearing Up"), or None
  return next((effect for effect in getEffects(discordID, side, unit) if effect.get('windUpMove')), None)

def skipsTurn(discordID, side, unit):
  # the status that makes the unit skip its turn (Asleep, Channeling, Stunned), or None
  return next((effect for effect in getEffects(discordID, side, unit) if effect.get('skipTurn')), None)

def isDebuffImmune(discordID, side, unit):
  return any(effect.get('debuffImmune') for effect in getEffects(discordID, side, unit))

def isDamageImmune(discordID, side, unit):
  return any(effect.get('damageImmune') for effect in getEffects(discordID, side, unit))


# ============================================================================
# STATS / HP
# ============================================================================

def statModifier(discordID, side, unit, code):
  # total % change to 1 stat (AA-EE) from every buff, debuff and stack on the unit
  total = 0
  for effect in getEffects(discordID, side, unit):
    total += effect.get('stats', {}).get(code, 0)
    total += effect.get('perStack', {}).get(code, 0) * effect.get('stacks', 0)
    if code == 'BB' and effect.get('atkPerDebuff'):
      total += effect['atkPerDebuff'] * debuffCount(discordID, side, unit)  # SSR Hazi's Rage
  return total

def maxHP(discordID, side, unit):
  # AA buffs / debuffs change max hp by a %
  base = battleStats[discordID][side][unit]['maxEhp']
  return max(1, int(base * (1 + statModifier(discordID, side, unit, 'AA') / 100)))

def attackStat(discordID, side, unit):
  return battleStats[discordID][side][unit]['attack'] * max(0, 1 + statModifier(discordID, side, unit, 'BB') / 100)

def evasionStat(discordID, side, unit):
  return baseEvasion(discordID, side, unit) + statModifier(discordID, side, unit, 'EE')

def baseEvasion(discordID, side, unit):
  # the unit's EVA before buffs / debuffs. The Giclops Head's (enemyEvasionFollows in utils.py) is the % of HP the Body has left,
  # only the minimum below "below" % (or when there is no Body standing)
  stats = battleStats[discordID][side][unit]
  follow = stats.get('evasionFollows')
  if not follow:
    return stats['evasion']
  leader = next((other for other in aliveUnits(discordID, side) if (battleStats[discordID][side][other].get('kind') or enemyKind(other)) == follow['follows']), None)
  percent = battleStats[discordID][side][leader]['ehp'] / maxHP(discordID, side, leader) * 100 if leader else 0
  return int(percent) if percent >= follow['below'] else follow['minimum']

def damageTakenMultiplier(discordID, side, unit):
  # CC +30 = take 30% less damage, CC -25 = take 25% more
  # an equipped item's defense bonus counts the same way
  defense = statModifier(discordID, side, unit, 'CC') + battleStats[discordID][side][unit].get('itemDefense', 0)
  return max(0, 1 - defense / 100)

def isAlive(discordID, side, unit):
  return battleStats[discordID][side][unit]['ehp'] > 0

def aliveUnits(discordID, side):
  return [unit for unit, stats in battleStats[discordID][side].items() if stats['ehp'] > 0]

def otherSide(side):
  return 'enemies' if side == 'players' else 'players'

def dealDamage(discordID, side, unit, amount, chip=False, notes=None):
  # takes hp away and returns the damage done, 0 hp = defeated (chip = Burn / Bleed damage)
  # notes = a list that gets what Barriers blocked and Retribution stored (SSR Hazi), for the log
  stats = battleStats[discordID][side][unit]
  if stats['ehp'] <= 0 or isDamageImmune(discordID, side, unit):
    return 0
  full = max(0, int(round(amount)))
  amount = shieldDamage(discordID, side, unit, full, notes)  # what gets past SSR Hazi's Barriers and Retribution
  hpBefore = stats['ehp']
  stats['ehp'] = max(0, stats['ehp'] - amount)
  for effect in getEffects(discordID, side, unit):
    if 'hpLost' in effect:
      effect['hpLost'] += amount  # SSR Steven's Ragebait
  # Garry's Mod (enemySummons): every "everyDamage" damage taken summons 1 more enemy (processSummons brings it in)
  summon = stats.get('summon')
  if summon:
    stats['damageTaken'] += amount
    due = stats['damageTaken'] // summon['everyDamage'] - stats['summonCount']
    if due > 0 and stats['ehp'] > 0:
      stats['summonCount'] += due
      battleInfo[discordID]['summonsDue'] += [(side, unit)] * due
  # Dave (enemyRewinds): an ally of his that takes more than "rewindOver" damage in 1 turn makes him Rewind (processRewinds does it)
  if side == 'enemies':
    stats['tookThisTurn'] = stats.get('tookThisTurn', 0) + (min(amount, hpBefore) if chip else amount)
    for ally in aliveUnits(discordID, side):
      limit = battleStats[discordID][side][ally].get('rewindOver')
      if limit and ally != unit and stats['tookThisTurn'] > limit:
        battleInfo[discordID]['rewindsDue'].append((ally, unit))
  # the Courtyard Droll (enemyBlasts): dropping below half hp sets off his Hidden C4, once per battle (processBlasts does it)
  blast = stats.get('blast')
  if blast and 0 < stats['ehp'] < maxHP(discordID, side, unit) * blast['belowHP'] / 100:
    stats['blast'] = None
    battleInfo[discordID]['blastsDue'].append((side, unit, blast))
  # Dave (enemyChipRewinds): Burn / Bleed can't take his allies down while he is standing
  saver = next((ally for ally in aliveUnits(discordID, side) if battleStats[discordID][side][ally].get('chipRewind')), None)
  if chip and stats['ehp'] == 0 and saver:
    cleanse(discordID, side, unit)
    stats['ehp'] = min(maxHP(discordID, side, unit), battleStats[discordID][side][saver]['chipRewind'])
    queueLog(discordID, f"⏪ **{displayName(discordID, side, saver)}** rewinds **{displayName(discordID, side, unit)}** back to {stats['ehp']} HP!")
    battleInfo[discordID]['track']['rewound'].add(unit)  # achievements (I Don't Use Time Travel Anymore)
  if side == 'players':
    stats['tookThisTurn'] = stats.get('tookThisTurn', 0) + amount
    item_helper.playerHurt(discordID, unit)  # the Hearts Candies and Timetables items
  if stats['ehp'] == 0:
    handleDefeat(discordID, side, unit)
  return full

def shieldDamage(discordID, side, unit, amount, notes=None):
  # SSR Hazi: Barriers (Defiance, Rage) take the damage before hp does, then the Retribution stance stores its % of what is left
  # as Stored Rage instead. Returns the damage that still comes off the unit's hp
  for barrier in [effect for effect in getEffects(discordID, side, unit) if effect.get('barrier')]:
    blocked = min(amount, barrier['barrier'])
    if blocked <= 0:
      break
    barrier['barrier'] -= blocked
    amount -= blocked
    broke = barrier['barrier'] <= 0
    if broke:
      removeEffect(discordID, barrier)
    if notes is not None:
      notes.append(f"{blocked} blocked by {barrier['name']}" + (", it broke" if broke else ""))
  stance = next((effect for effect in getEffects(discordID, side, unit) if effect.get('storeDamage')), None)
  stored = round(amount * stance['storeDamage'] / 100) if stance else 0
  if stored:
    addStatus(discordID, side, unit, "Stored Rage", addStacks=stored, stackLabel=True)
    amount -= stored
    if notes is not None:
      notes.append(f"{stored} stored as Rage")
  # SSR AJ's Vim and Vigor: that % of what is left heals the unit's teammates instead (split evenly)
  share = next((effect for effect in getEffects(discordID, side, unit) if effect.get('shareDamage')), None)
  allies = [ally for ally in aliveUnits(discordID, side) if ally != unit] if share else []
  shared = round(amount * share['shareDamage'] / 100) if allies else 0
  if shared:
    amount -= shared
    healed = sum(healUnit(discordID, side, ally, shared / len(allies)) for ally in allies)
    if notes is not None:
      notes.append(f"{shared} went to the team as healing (+{healed} HP)")
  return amount

def noteText(notes):
  return f" ({', '.join(notes)})" if notes else ""

def payHP(discordID, side, unit, amount):
  # hp the user pays for their own move (Eat Note, SMASH! recoil, Indecision), this never knocks them out
  stats = battleStats[discordID][side][unit]
  lost = max(0, min(int(round(amount)), stats['ehp'] - 1))
  stats['ehp'] -= lost
  return lost

def healUnit(discordID, side, unit, amount):
  # heals up to max hp (knocked out units can't be healed), returns how much was healed
  stats = battleStats[discordID][side][unit]
  if stats['ehp'] <= 0:
    return 0
  before = stats['ehp']
  stats['ehp'] = min(maxHP(discordID, side, unit), stats['ehp'] + max(0, int(round(amount))))
  return max(0, stats['ehp'] - before)

def handleDefeat(discordID, side, unit):
  queueLog(discordID, f"💀 **{displayName(discordID, side, unit)}** was defeated!")
  if side == 'players':
    # achievements: which team member went down, in which round, and what did it (a move, Burn / Bleed, a blast, last words)
    info = battleInfo[discordID]
    cause = info.get('cause')
    info['track']['deaths'].append({"unit": unit, "round": info['round'],
                                    "cause": (cause['side'], cause['actor'], cause['ability']) if isinstance(cause, dict) else cause})
  if side == 'enemies':
    battleInfo[discordID]['fallen'].append(unit)
  martyr = next((effect for effect in getEffects(discordID, side, unit) if effect.get('explodePerMark')), None)
  # everything on a defeated unit goes away
  battleEffects[discordID] = [effect for effect in battleEffects[discordID] if not (effect['side'] == side and effect['unit'] == unit)]
  # SSR Scottie's Martyrdom (Option P): getting knocked out while it is up makes every Doom Mark explode
  if martyr:
    explodeDoomMarks(discordID, side, unit, martyr['explodePerMark'])
  # the Conquistador's Loot & Pillage (enemyLoot in utils.py): a party member going down while he is standing loses the player
  # Grist, main.py takes it away when the battle ends unless the player won
  if side == 'players':
    for thief in aliveUnits(discordID, 'enemies'):
      loot = battleStats[discordID]['enemies'][thief].get('loot')
      if loot:
        battleInfo[discordID]['stolenGrist'] += loot
        queueLog(discordID, f"💰 **{displayName(discordID, 'enemies', thief)}** looted {loot} Grist! "
                            f"(beat him to get all {battleInfo[discordID]['stolenGrist']} back)")
  # enemies it summoned (Garry's Mod's Addonshields) vanish along with it
  for other, stats in battleStats[discordID][side].items():
    if stats.get('summoner') == unit and stats['ehp'] > 0:
      stats['ehp'] = 0
      battleEffects[discordID] = [effect for effect in battleEffects[discordID] if not (effect['side'] == side and effect['unit'] == other)]
      queueLog(discordID, f"💨 **{displayName(discordID, side, other)}** vanishes!")
  if side == 'players':
    item_helper.playerDown(discordID, unit)  # the Hidden C4 item

def afterMove(discordID):
  # everything that happens once a move is in the log (again if one of them caused another one)
  info = battleInfo[discordID]
  while (info['blastsDue'] or info['rewindsDue'] or info['fallen']) and not info['result']:
    processBlasts(discordID)
    processRewinds(discordID)
    processRevives(discordID)
    processLastWords(discordID)
  processSummons(discordID)
  strengthInNumbers(discordID)

def processRevives(discordID):
  # the Lich (enemyRaisers in utils.py): while it stands, the allies that went down in this move come right back with a % of their max HP,
  # and it skips its next turn (once, however many it raised). It can't raise itself
  info, enemies = battleInfo[discordID], battleStats[discordID]['enemies']
  raiser = next((unit for unit in aliveUnits(discordID, 'enemies') if enemies[unit].get('raises')), None)
  raised = [unit for unit in info['fallen'] if raiser and unit != raiser and not enemies[unit].get('summoner')]
  if not raised:
    return
  for unit in raised:
    enemies[unit]['ehp'] = max(1, round(maxHP(discordID, 'enemies', unit) * enemies[raiser]['raises']['percentHP'] / 100))
  info['fallen'] = [unit for unit in info['fallen'] if unit not in raised]
  addStatus(discordID, 'enemies', raiser, "Raising the Dead", turns=1, addStacks=0, skipTurn=True, skipText=("💀", "is busy raising the dead"))
  addLog(discordID, f"💀 **{displayName(discordID, 'enemies', raiser)}** raises " + ", ".join(
    f"**{displayName(discordID, 'enemies', unit)}** ({enemies[unit]['ehp']} HP)" for unit in raised) + " back up! It skips its next turn")

def strengthInNumbers(discordID):
  # the Imp Gaggles (enemyPacks in utils.py): +"percent" % HP, ATK, DEF and EVA for every one of them standing (itself too), up to the max,
  # always the max while a "maxedBy" enemy (the Lich) stands. Worked out again whenever that number changes, HP above the new max is gone
  enemies = battleStats[discordID]['enemies']
  standing = aliveUnits(discordID, 'enemies')
  for kind, pack in enemyPacks.items():
    members = [unit for unit in standing if enemies[unit].get('pack') == kind]
    leader = any((enemies[unit].get('kind') or enemyKind(unit)) in pack.get('maxedBy', []) for unit in standing)
    count = pack['max'] if leader else min(len(members), pack['max'])
    for unit in members:
      stats = enemies[unit]
      status = findEffect(discordID, 'enemies', unit, pack['name'], 'status') or addStatus(discordID, 'enemies', unit, pack['name'], addStacks=0, stackLabel=True)
      status['stacks'] = count
      if stats.get('packCount') == count:
        continue
      base, boosted = stats['packBase'], pack.get('stats', ["hp", "attack", "defense", "evasion"])
      grow = {stat: 1 + count * pack['percent'] / 100 if stat in boosted else 1 for stat in ("hp", "attack", "defense", "evasion")}
      stats.update(attack=base['attack'] * grow['attack'], evasion=base['evasion'] * grow['evasion'], packCount=count,
                   maxEhp=int(base['hp'] * grow['hp']) + int(base['defense'] * grow['defense'] * 1.2))  # an enemy's DEF is extra HP (enemyStats)
      if stats.pop('packFresh', False):
        stats['ehp'] = stats['maxEhp']  # the fight starts with them at their full HP
      clampHP(discordID, 'enemies', unit)

def processLastWords(discordID):
  # what Rose, Dave and Jade do when they are defeated (enemyLastWords in utils.py)
  info = battleInfo[discordID]
  fallen, info['fallen'] = info['fallen'], []
  for unit in fallen:
    last = battleStats[discordID]['enemies'][unit].get('lastWords')
    if not last:
      continue
    parts, turns = [], last.get('turns')
    lasts = turnsText(turns) if turns else " for the rest of the battle"
    if last.get('percentMaxHP'):
      standing, outer, info['cause'] = aliveUnits(discordID, 'players'), info['cause'], ("lastWords", unit)
      for target in standing:
        damage = computeDamage(discordID, 'enemies', unit, 'players', target, {"percentMaxHP": last['percentMaxHP']})[0]
        parts.append(f"**{displayName(discordID, 'players', target)}** took {dealDamage(discordID, 'players', target, damage)}")
      info['cause'] = outer
      info['track']['lastWords'].append((unit, aliveUnits(discordID, 'players') == standing))  # achievements: nobody went down from it
      info['blownUp'] = not aliveUnits(discordID, 'players')  # like the Courtyard Droll's C4: taking everyone down with her is a defeat
    allies = aliveUnits(discordID, 'enemies') if last.get('buff') else []
    for ally in allies:
      applyStatChange(discordID, 'enemies', ally, last['text'], last['buff'], turns, 'buff')
    if allies:
      parts.append(f"{formatStats(last['buff'])} for {groupName(discordID, 'enemies', allies)}{lasts}")
    if last.get('debuff'):
      stats = {code: -amount for code, amount in last['debuff'].items()}
      order, hit = turnOrder[discordID], []
      for target in aliveUnits(discordID, 'players'):
        # ATK / ACC debuffs: whoever already went this round gets it for their turn next round
        went = turns and ('BB' in stats or 'DD' in stats) and info['phase'] == 'players' and order.index(target) <= order.index(whosTurn[discordID])
        if applyStatChange(discordID, 'players', target, last['text'], stats, turns + 1 if went else turns, 'debuff'):
          hit.append(target)
      if hit:
        parts.append(f"{formatStats(stats)} on {groupName(discordID, 'players', hit)}{lasts}")
    addLog(discordID, f"{'💥' if last.get('percentMaxHP') else '🌟'} **{displayName(discordID, 'enemies', unit)}** {last['text']}! {', '.join(parts)}")

def processBlasts(discordID):
  # the Courtyard Droll's Hidden C4 (enemyBlasts in utils.py): everyone still standing on both sides takes a % of their own max hp
  info = battleInfo[discordID]
  while info['blastsDue'] and not info['result']:
    side, unit, blast = info['blastsDue'].pop(0)
    if not isAlive(discordID, side, unit) and not blast.get('onDeath'):
      continue  # (the Hidden C4 item goes off when the team member that has it goes down)
    hurt, outer, info['cause'] = [], info['cause'], ("blast", unit)
    info['track']['enemyBlast'] |= side == 'enemies'  # achievements (Expert Defuser)
    for targetSide in (otherSide(side), side):
      for target in aliveUnits(discordID, targetSide):
        damage = computeDamage(discordID, side, unit, targetSide, target, {"percentMaxHP": blast['percentMaxHP']})[0]
        hurt.append(f"**{displayName(discordID, targetSide, target)}** took {dealDamage(discordID, targetSide, target, damage)}")
    info['cause'] = outer
    addLog(discordID, f"💣 **{displayName(discordID, side, unit)}** reveals a **{blast['name']}** and it blows up! 💥 {', '.join(hurt)}")
    info['blownUp'] = not aliveUnits(discordID, 'players')

def processRewinds(discordID):
  # Dave's Rewind (enemyRewinds in utils.py): an ally of his took too much damage this turn, so he clears all debuffs on his team and
  # everyone on it heals that much (once per move: if it was several allies, the one that took the most counts)
  info = battleInfo[discordID]
  due, info['rewindsDue'] = info['rewindsDue'], []
  enemies = battleStats[discordID]['enemies']
  for rewinder in dict.fromkeys(ally for ally, _ in due):
    if info['result'] or not isAlive(discordID, 'enemies', rewinder):
      continue
    hurt = max((unit for ally, unit in due if ally == rewinder), key=lambda unit: enemies[unit]['tookThisTurn'])
    amount = enemies[hurt]['tookThisTurn']
    for unit in aliveUnits(discordID, 'enemies'):
      cleanse(discordID, 'enemies', unit)
      healUnit(discordID, 'enemies', unit, amount)
    # allies that went down in the same move come back (enemyChipRewinds)
    saved = [unit for unit in info['fallen'] if not enemies[unit].get('summoner')] if enemies[rewinder].get('chipRewind') else []
    for unit in saved:
      enemies[unit]['ehp'] = min(maxHP(discordID, 'enemies', unit), enemies[rewinder]['chipRewind'])
    info['fallen'] = [unit for unit in info['fallen'] if unit not in saved]
    info['track']['rewound'].update(saved)  # achievements (I Don't Use Time Travel Anymore)
    addLog(discordID, f"⏪ **{displayName(discordID, 'enemies', rewinder)}** uses **Rewind**! **{displayName(discordID, 'enemies', hurt)}** "
                      f"took {amount} damage, so all enemies heal {amount} HP and their debuffs are cleared"
                      + "".join(f", **{displayName(discordID, 'enemies', unit)}** is back with {enemies[unit]['ehp']} HP" for unit in saved))
  for _, unit in due:
    enemies[unit]['tookThisTurn'] = 0  # the next Rewind needs that much damage again

def processSummons(discordID):
  # Garry's Mod (enemySummons in utils.py): brings in the enemies dealDamage said are due, after the move that caused them.
  # A summon uses its first move straight away (Addonshield's Draw Attack protects Garry's Mod right away), then acts every enemy turn
  info = battleInfo[discordID]
  while info['summonsDue'] and not info['result']:
    side, summoner = info['summonsDue'].pop(0)
    if not isAlive(discordID, side, summoner):
      continue
    kind = battleStats[discordID][side][summoner]['summon']['summon']
    number = sum(1 for stats in battleStats[discordID][side].values() if stats.get('kind') == kind) + 1
    unit = f"{kind}{number}"
    battleStats[discordID][side][unit] = dict(enemyStats(kind, info['absorbed']), kind=kind, summoner=summoner, slot=number - 1)
    allAbilities[discordID][side][unit] = enemyAbilities[kind]
    info['names'][side][unit] = kind if number == 1 else f"{kind} {number}"
    addLog(discordID, f"✨ **{displayName(discordID, side, summoner)}** summons **{displayName(discordID, side, unit)}**!")
    firstMove = next(iter(allAbilities[discordID][side][unit]), None)
    if firstMove:
      optionChecks(discordID, side, unit, firstMove, allAbilities[discordID][side][unit][firstMove])

def absorbedStats(absorbed):
  # the base ATK, DEF and EVA of the absorbed foes added together (Ultimate Weapon)
  return [sum(enemyAttributes[enemyKind(foe)][stat] for foe in absorbed) for stat in (1, 2, 4)]

def enemyKind(enemy):
  # the enemyAttributes / enemyAbilities name of an enemy: numbered copies ("Imp Gaggle2") are the same enemy as "Imp Gaggle"
  return enemy if enemy in enemyAttributes else enemy.rstrip("0123456789")

def foeNames(foes):
  return " & ".join(getDisplayNames([], foes)['enemies'].values())

def absorbButton(discordID):
  # the Ultimate Weapon's button: (its name, can it be pressed), None when it isn't equipped
  info = battleInfo[discordID]
  if not item_helper.absorbs(discordID):
    return None
  return "Release" if info['absorbed'] else "Absorb", not info['released']

def absorbedFoes(discordID):
  # the foes inside the Ultimate Weapon, None when it isn't equipped. main.py asks before the battle gets thrown away
  return battleInfo[discordID]['absorbed'] if battleExists(discordID) and item_helper.absorbs(discordID) else None

def pressAbsorb(discordID):
  # Absorb: every enemy that is still standing goes into the Ultimate Weapon, which wins the battle
  # Release: the absorbed foes join this battle at full hp, and their stats come off the other enemies. They only leave the weapon for
  # good when the player wins (main.py saves it then), otherwise releasing one and retreating would be a free way to get rid of it
  info, enemies = battleInfo[discordID], battleStats[discordID]['enemies']
  if not info['absorbed']:
    info['absorbed'] = [unit for unit in aliveUnits(discordID, 'enemies') if not enemies[unit].get('summoner')]
    info['track']['absorbed'] = list(info['absorbed'])  # achievements (Unnecessary Force)
    for stats in enemies.values():
      stats['ehp'] = 0
    addLog(discordID, f"⚜️ Absorbed **{foeNames(info['absorbed'])}**!")
    checkBattleOver(discordID)
    return
  foes, info['absorbed'], info['released'] = info['absorbed'], [], True
  for unit, stats in enemies.items():
    base = enemyStats(stats.get('kind') or enemyKind(unit))
    stats.update({stat: base[stat] for stat in ('attack', 'evasion', 'defense', 'maxEhp')})
    if base.get('packBase'):
      stats.update(packBase=base['packBase'], packCount=None)  # Strength in Numbers gets worked out again from the new base stats
    clampHP(discordID, 'enemies', unit)
  for foe, name in getDisplayNames([], foes)['enemies'].items():
    unit = f"Released {foe}"  # its own name could already be in this battle
    enemies[unit] = dict(enemyStats(enemyKind(foe)), kind=enemyKind(foe))
    allAbilities[discordID]['enemies'][unit] = enemyAbilities[enemyKind(foe)]
    info['names']['enemies'][unit] = f"{name} (Released)"
  addLog(discordID, f"⚜️ Released **{foeNames(foes)}** into the fight!")
  strengthInNumbers(discordID)

def shuffleButton(discordID):
  # the 3 in the Morning Dress's Shuffle button: True = it can be pressed, False = greyed out, None = it isn't equipped
  return item_helper.shuffleButton(discordID)

def pressShuffle(discordID):
  # the 3 in the Morning Dress: once per battle the enemies get a new random turn order (nothing happens with fewer than 2 standing)
  enemies, standing = battleStats[discordID]['enemies'], aliveUnits(discordID, 'enemies')
  item = item_helper.useShuffle(discordID) if len(standing) >= 2 else None
  if not item:
    return
  shuffled = list(enemies)
  while [unit for unit in shuffled if unit in standing] == standing:  # until the order really is a different one
    shuffled = random.sample(list(enemies), len(enemies))
  battleStats[discordID]['enemies'] = {unit: enemies[unit] for unit in shuffled}  # enemyTurn goes through them in this order
  addLog(discordID, f"{item_helper.icon(item)} **{item['name']}**: the enemies' new turn order is "
                    + " > ".join(f"**{displayName(discordID, 'enemies', unit)}**" for unit in shuffled if unit in standing))

def explodeDoomMarks(discordID, side, unit, perMark):
  foeSide = otherSide(side)
  blasts = []
  for foe in aliveUnits(discordID, foeSide):
    marks = stackCount(discordID, foeSide, foe, "Doom Mark")
    if marks:
      removeStatus(discordID, foeSide, foe, "Doom Mark")
      blasts.append((foe, marks * perMark))
  if not blasts:
    return
  hits = ", ".join(f"**{displayName(discordID, foeSide, foe)}** for {damage}" for foe, damage in blasts)
  queueLog(discordID, f"💥 **{displayName(discordID, side, unit)}**'s Doom Marks explode and hit {hits}!")
  for foe, damage in blasts:
    dealDamage(discordID, foeSide, foe, damage)

def clampHP(discordID, side, unit):
  stats = battleStats[discordID][side][unit]
  stats['ehp'] = min(stats['ehp'], maxHP(discordID, side, unit))

def clampAllHP(discordID):
  for side in ('players', 'enemies'):
    for unit in battleStats[discordID][side]:
      clampHP(discordID, side, unit)


# ============================================================================
# INFO FOR MAIN.PY (embed + buttons)
# ============================================================================

def battleExists(discordID):
  return discordID in battleInfo

def stolenGrist(discordID):
  # Grist the Conquistador looted this battle (enemyLoot), main.py asks before the battle gets thrown away
  return battleInfo[discordID]['stolenGrist'] if battleExists(discordID) else 0

def getBattleResult(discordID):
  # None while the battle is still going, otherwise "victory" / "defeat"
  return battleInfo[discordID]['result'] if battleExists(discordID) else None

def abilityStatus(discordID, side, unit, abilityName):
  # (can it be used right now?, short reason shown on the button like "2t" or "used")
  info = battleInfo[discordID]
  key = (side, unit, abilityName)
  if key in info['usedOnce']:
    return False, "used"
  # SSR Hazi's Rage: only 1 move can be used while it lasts
  locked = next((effect for effect in getEffects(discordID, side, unit) if effect.get('onlyMove')), None)
  if locked and abilityName != locked['onlyMove']:
    return False, locked['name']
  readyRound = info['cooldowns'].get(key, 0)
  if readyRound > info['round']:
    return False, f"{readyRound - info['round']}t"
  letters, params = splitOptions(allAbilities[discordID][side][unit][abilityName])
  if info['round'] < params.get('requiresRound', 0):
    return False, f"turn {params['requiresRound']}+"
  marks = totalStacks(discordID, otherSide(side), "Doom Mark")
  if marks < params.get('requiresMarks', 0):
    return False, f"{marks}/{params['requiresMarks']} marks"
  if 'moreDebuffsThan' in params and not any(debuffCount(discordID, side, ally) > params['moreDebuffsThan'] for ally in aliveUnits(discordID, side)):
    return False, "not enough debuffs"  # Rose's Lessons in Showmanship
  if params.get('needsDebuff') and not debuffCount(discordID, side, unit):
    return False, "no debuffs"  # the Giclops Head's Eye Cleanse
  if params.get('othersOnly') and not allyChoices(discordID, side, unit, params):
    return False, "no ally"  # SSR Casey: nobody else is standing, or they all have Refrain already
  return True, ""

def getAbilityButtons(discordID):
  # The current character's abilities in button order: [{"name", "ready", "note"}]
  actor = whosTurn[discordID]
  buttons = []
  for abilityName in allAbilities[discordID]['players'][actor]:
    ready, note = abilityStatus(discordID, 'players', actor, abilityName)
    buttons.append({"name": abilityName, "ready": ready, "note": note})
  return buttons

def getTargetChoices(discordID, abilityIndex):
  # Options F / G: when the move needs a picked target and there is more than 1 choice,
  # returns [(unit, display name)] so main.py can show target buttons, otherwise None
  actor = whosTurn[discordID]
  abilities = allAbilities[discordID]['players'][actor]
  abilityNames = list(abilities.keys())
  if not 0 <= abilityIndex < len(abilityNames):
    return None
  letters, params = splitOptions(abilities[abilityNames[abilityIndex]])
  if 'O' in letters and params.get('outcomes') and 'F' not in letters:
    return None  # random outcome, nothing to pick (an F next to the outcomes means the enemy gets picked first, like Pick Up)
  if ('F' in letters or 'A' in letters) and 'B' not in letters:
    side = 'enemies'
  elif 'G' in letters and 'C' not in letters:
    side = 'players'
  else:
    return None
  units = allyChoices(discordID, side, actor, params) if side == 'players' else aliveUnits(discordID, side)
  choices = [(unit, displayName(discordID, side, unit)) for unit in units]
  return choices if len(choices) > 1 else None

def getBattleSummary(discordID):
  # Everything main.py needs to draw the battle embed
  info = battleInfo[discordID]

  def unitRows(side):
    rows = []
    for unit, stats in battleStats[discordID][side].items():
      rows.append({
        "unit": unit,
        "name": displayName(discordID, side, unit),
        "hp": stats['ehp'],
        "maxHp": maxHP(discordID, side, unit),
        "alive": stats['ehp'] > 0,
        "effects": describeEffects(discordID, side, unit),
        "current": side == 'players' and unit == whosTurn.get(discordID) and not info['result'],
        # Cheegsprite (enemyStatsShown in utils.py): his stats under his name
        "stats": {"ATK": stats['attack'], "DEF": stats['defense'], "ACC": stats['accuracy'], "EVA": stats['evasion']} if stats.get('showStats') else None,
      })
    return rows

  spot = info['voidSpot']
  return {
    "round": info['round'],
    "turn": displayName(discordID, 'players', whosTurn[discordID]),
    "result": info['result'],
    "players": unitRows('players'),
    "enemies": unitRows('enemies'),
    "field": f"🌀 Void Spot: {spot['power']}% power, bursts in {spot['turns']}t" if spot else None,
    "log": list(battleLog[discordID]),
    "hideHP": item_helper.hidesHP(discordID),  # hide_hp items (Noah's Larpometer) hide everyone's HP in the embed
    # summoned enemies that are still standing, for drawing them on the battle screen: [(kind, slot)]
    "summoned": [(stats['kind'], stats['slot']) for stats in battleStats[discordID]['enemies'].values()
                 if stats.get('summoner') and stats['ehp'] > 0],
  }

def describeEffects(discordID, side, unit):
  # Short text of everything on a unit, like "ATK+10% DEF+10% (3t), Taunt (1t), Bleed x2 (1t)"
  parts = []
  if battleStats[discordID][side][unit].get('evasionFollows'):
    parts.append(f"EVA {baseEvasion(discordID, side, unit)}")  # the Giclops Head: its EVA changes with the Body's HP
  lingering = {}
  for effect in getEffects(discordID, side, unit):
    turns = f" ({effect['turns']}t)" if effect.get('turns') else ""
    if effect['kind'] in ('buff', 'debuff'):
      label = f"{effect['label']} " if effect.get('label') else ""
      parts.append(f"{label}{formatStats(effect['stats'])}{turns}")
    elif effect['kind'] == 'dot':
      count, shownTurns = lingering.get(effect['name'], (0, turns))
      lingering[effect['name']] = (count + 1, shownTurns)
    else:
      stacks = f" x{effect['stacks']}" if effect.get('stackLabel') else ""
      melody = f": {effect['melody']}" if effect.get('melody') else ""  # SSR Casey's Refrain: the move that was remembered
      if effect.get('grudgeDebuff'):  # SSR Hazi's Grudge: what it costs and who it is against
        lost = formatStats({code: -amount for code, amount in effect['grudgeDebuff'].items()})
        melody = f": {lost} vs {displayName(discordID, otherSide(side), effect['grudgeAgainst'])}"
      # SSR Hazi: Rage's buff (with the atk it gets for his debuffs) and what is left of a Barrier
      shown = dict(effect.get('stats', {}))
      if effect.get('atkPerDebuff'):
        shown['BB'] = shown.get('BB', 0) + effect['atkPerDebuff'] * debuffCount(discordID, side, unit)
      extra = (f" {formatStats(shown)}" if shown else "") + (f" {effect['barrier']} HP" if effect.get('barrier') else "")
      parts.append(f"{effect['name']}{melody}{extra}{stacks}{turns}")
  for name, (count, turns) in lingering.items():
    parts.append(f"{name}{f' x{count}' if count > 1 else ''}{turns}")
  return ", ".join(parts)

def displayName(discordID, side, unit):
  return battleInfo[discordID]['names'][side].get(unit, unit)


# ============================================================================
# BATTLE LOG (shown in the embed)
# ============================================================================

def addLog(discordID, text):
  # add a line to the battle log, then any lines that were waiting for it (like "X was defeated!")
  if discordID not in battleLog:
    return
  battleLog[discordID].append(text)
  flushLog(discordID)

def queueLog(discordID, text):
  battleInfo[discordID]['pending'].append(text)

def flushLog(discordID):
  pending = battleInfo[discordID]['pending']
  battleLog[discordID].extend(pending)
  pending.clear()
  del battleLog[discordID][:-LOG_LIMIT]

def writeMoveLog(discordID, move):
  # 1 line per move: "🔹 **R Abraize** used **Punch**: hit **Ruffian 1** for 10"
  if move.get('logged'):
    return
  move['logged'] = True
  icon = "🔹" if move['side'] == 'players' else "🔸"
  if move.get('flavor'):
    # Cheegsprite's lines: the move's name is the whole line, "🔸 **Cheegsprite** yawns slightly"
    name = displayName(discordID, move['side'], move['actor'])
    addLog(discordID, f"{icon} " + move['ability'].replace(name, f"**{name}**", 1))
    return
  dice = " 🎲" if move.get('lucky') else ""
  line = f"{icon} **{displayName(discordID, move['side'], move['actor'])}** used **{move['ability']}**{dice}"
  if move['parts']:
    line += ": " + ", ".join(move['parts'])
  addLog(discordID, line)

def formatStats(stats):
  # {"BB": 10, "DD": -15} -> "ATK+10% ACC-15%"
  return " ".join(f"{statNames.get(code, code)}{amount:+g}%" for code, amount in stats.items() if amount)

def turnsText(turns):
  return " (this turn)" if turns == 0 else f" ({turns}t)"

def groupName(discordID, side, units, actor=None):
  # "self" / "the team" / "all enemies" / list of names, for the log
  if not units:
    return "nobody"
  if units == [actor]:
    return "self"
  everyone = aliveUnits(discordID, side)
  if len(units) > 1 and set(units) == set(everyone):
    return "the team" if side == 'players' else "all enemies"
  return ", ".join(f"**{displayName(discordID, side, unit)}**" for unit in units)


# ============================================================================
# BATTLE SETUP
# ============================================================================

def getAllAbilities(discordID, team, enemies):
  print("Getting abilities for players and enemies in battle of user", discordID)
  allAbilities = {
    "players": {team[i]: characterAbilities[team[i].lower()] for i in range(len(team))},
    "enemies": {enemies[i]: enemyAbilities[enemyKind(enemies[i])] for i in range(len(enemies))}
  }
  return allAbilities
  # return dictionary like this for when called by startBattle
  # allAbilities:
  #  {
  #    "players": {
  #        "r_abraize": {"Punch": ['A', 'F'], "Sleep": [...], "Missing Assignments": [...]},
  #        ...
  #    },
  #    "enemies": {
  #        "Ruffian1": {"Punch": ['A', 'F']},
  #        ...
  #    }
  #  }

def getStats(discordID, team, enemies, absorbed=()):
  allStats = {
    "players": {},
    "enemies": {}
  }

  for player in team:
    defenseHP = int(characterAttributes[player.lower()][2] * (1.0 if player in rChar else 1.5 if player in srChar else 2.0))
    ehp = characterAttributes[player.lower()][0] + defenseHP
    allStats['players'][player] = {
      "ehp": ehp,
      "maxEhp": ehp,
      "defenseHP": defenseHP,  # how much of it comes from defense (Rose's Quill of Echidna)
      "attack": characterAttributes[player.lower()][1],
      "evasion": characterAttributes[player.lower()][3],
      "accuracy": characterAttributes[player.lower()][4],
    }
    allStats['players'][player].update(characterPassives.get(player.lower(), {}))  # SSR Hazi's Grudge (holdGrudge)

  for enemy in enemies:
    allStats['enemies'][enemy] = enemyStats(enemyKind(enemy), absorbed)
    if enemyKind(enemy) != enemy:
      allStats['enemies'][enemy]['kind'] = enemyKind(enemy)  # a numbered copy ("Imp Gaggle2")

  return allStats

def enemyStats(enemy, absorbed=()):
  # an enemy's battle stats from enemyAttributes (also used for enemies summoned during the battle)
  attack, defense, evasion = absorbedStats([enemy, *absorbed])
  ehp = enemyAttributes[enemy][0] + int(defense * 1.2)
  stats = {
    "ehp": ehp,
    "maxEhp": ehp,
    "attack": attack,
    "evasion": evasion,
    "accuracy": enemyAttributes[enemy][5],
    "moves": enemyAttributes[enemy][3],
    "defense": defense,
  }
  if enemy in enemyStatsShown:
    stats['showStats'] = True  # Cheegsprite: getBattleSummary
  if enemy in enemyDeathBeams:
    stats['deathBeam'] = enemyDeathBeams[enemy]  # Cheegsprite: enemyTurn
  if enemy in enemySummons:
    # Garry's Mod: counts the damage he takes so dealDamage knows when to summon
    stats.update(summon=enemySummons[enemy], damageTaken=0, summonCount=0)
  if enemy in enemyLoot:
    stats['loot'] = enemyLoot[enemy]  # the Conquistador's Loot & Pillage (handleDefeat)
  if enemy in enemyBlasts:
    stats['blast'] = enemyBlasts[enemy]  # the Courtyard Droll's Hidden C4 (dealDamage)
  if enemy in enemyForesight:
    stats['foresight'] = True  # Rose: accEvaCheck and applyStatChange
  if enemy in enemyPremonitions:
    stats['premonition'] = enemyPremonitions[enemy]  # Rose: startRound
  if enemy in enemyRewinds:
    stats['rewindOver'] = enemyRewinds[enemy]  # Dave: dealDamage and processRewinds
  if enemy in enemyChipRewinds:
    stats['chipRewind'] = enemyChipRewinds[enemy]  # Dave: dealDamage and processRewinds
  if enemy in enemyNegates:
    stats['negates'] = enemyNegates[enemy]  # Dave: negateAttack
  if enemy in enemyLastWords:
    stats['lastWords'] = enemyLastWords[enemy]  # Rose, Dave and Jade: processLastWords
  if enemy in enemyRaisers:
    stats['raises'] = enemyRaisers[enemy]  # the Lich: processRevives
  if enemy in enemyImmunities:
    stats['immuneTo'] = enemyImmunities[enemy]  # the Ogre and the Lich can't Bleed: isImmuneTo
  if enemy in enemyTickResist:
    stats['tickResist'] = enemyTickResist[enemy]  # the Giclops takes half from Burn / Bleed: endRound
  if enemy in enemyEvasionFollows:
    stats['evasionFollows'] = enemyEvasionFollows[enemy]  # the Giclops Head: baseEvasion
  if enemy in enemyPacks:
    # the Imp Gaggles: strengthInNumbers works their stats out from these (1x) every time the number of them standing changes
    stats.update(pack=enemy, packBase={"attack": attack, "evasion": evasion, "hp": enemyAttributes[enemy][0], "defense": defense},
                 packCount=None, packFresh=True)
  return stats

def getDisplayNames(team, enemies):
  # short names for the embed: "r_abraize" -> "R Abraize", "Ruffian1" -> "Ruffian 1" (or just "Ruffian" when it is alone)
  names = {"players": {}, "enemies": {}}
  for member in team:
    rarity, _, base = member.partition('_')
    names['players'][member] = f"{rarity.upper()} {base.upper() if len(base) <= 2 else base.capitalize()}" if base else member  # "SSR AJ"
  for enemy in enemies:
    base = enemy.rstrip("0123456789")
    sameKind = [other for other in enemies if other.rstrip("0123456789") == base]
    if base != enemy and len(sameKind) > 1:
      names['enemies'][enemy] = f"{base} {enemy[len(base):]}"
    else:
      names['enemies'][enemy] = base or enemy
  return names

def calculateTurnOrder(discordID, team, enemies):
  print("Calculating turn order for battle of user", discordID)
  # from team array/dictionary in that order then it should be enemies in that order (mostly doesnt matter as
  # there is only one enemy and the only double battle is a ruffian so priority between them doesnt matter)
  switch = ["0"]                    # used to indicate that it is the enemies turn (to remove buttons)
  order = team + switch + enemies
  return order
