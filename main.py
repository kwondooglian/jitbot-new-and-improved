import asyncio
import io
import os
import discord
from discord.ext import commands
from discord import app_commands
from pymongo import MongoClient
from pymongo.errors import PyMongoError
import random
from collections import Counter
from PIL import Image
from dotenv import load_dotenv
import traceback

from battle import *
from utils import *
from banner_helper import loadBanners, findBanner, pickCharacter, getRarity, shortDescription, RARITY_ORDER
from item_helper import loadItems, findItem, itemTitle, ownedItems, isUnequip, rollItemDrops, gristBonus, SHOP_IMAGE, MAX_STORE_ITEMS
import daily_helper
import achievement_helper

load_dotenv("token.env")

MONGO_URI = "mongodb://localhost:27017"
DB_NAME = "jitstuck"
COLLECTION_NAME = "inventory"

# Mongo Uses DBS called "jitstuck" and assumes a collection called "inventory"

client = MongoClient(MONGO_URI)
db = client[DB_NAME]
inventory_collection = db[COLLECTION_NAME]

# main.py - basic discord.py bot that goes online

# Put your bot token in the DISCORD_TOKEN environment variable
TOKEN = os.getenv("DISCORD_TOKEN")

if not TOKEN:
    raise RuntimeError("DISCORD_TOKEN environment variable not set")

intents = discord.Intents.default()
intents.message_content = True  # enable if you want text commands (enable in dev portal if required)
intents.members = True

# Every new player gets this inventory document. on_ready, on_member_join and a player's first slash command all use it,
# so a new inventory always looks the same
def add_new_player(user):
    """Writes a new inventory for a player who doesn't have one yet, people who already have one aren't changed.
    Returns True when a new inventory was made."""
    if user.bot:  # Skip bots
        return False
    user_data = {
        "user_id": user.id,
        "username": str(user),
        "inventory": {},
        "rolls": 10,  # Starting rolls,
        "counter": 0,
        "team": []
    }
    # Use upsert to avoid duplicates
    result = inventory_collection.update_one(
        {"user_id": user.id},
        {"$setOnInsert": user_data},
        upsert=True
    )
    return result.upserted_id is not None


class PlayerTree(app_commands.CommandTree):
    """The bot's slash commands. Before any of them runs, someone using the bot for the first time gets their inventory
    (on_ready and on_member_join cover most people, this catches anyone they missed)."""

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.type is discord.InteractionType.autocomplete:
            return True  # they are still typing, it happens when the command is actually sent
        try:
            if add_new_player(interaction.user):
                print(f"New player: made an inventory for {interaction.user}")
        except PyMongoError as error:
            print(f"Couldn't make an inventory for {interaction.user}: {error}")
        return True  # the command always runs


bot = commands.Bot(command_prefix="/", intents=intents, help_command=None, tree_cls=PlayerTree)
startup_done = False  # on_ready runs again every time the bot reconnects, this makes the inBattle reset only happen on startup

@bot.event
async def on_ready():
    global startup_done
    print(f"Logged in as {bot.user} (ID: {bot.user.id})")
    await bot.change_presence(activity=discord.Activity(type=discord.ActivityType.playing, name="Gacha Game"))
    print("teeesst")

    # Change inBattle to false for all users on bot startup
    # (not after a reconnect, the battles in memory are still going then and someone could start a second one)
    if not startup_done:
        inventory_collection.update_many({}, {"$set": {"inBattle": False}})
        close_pity_for_ssr_owners()
        startup_done = True

    # Add all users from all guilds to MongoDB
    for guild in bot.guilds:
        for member in guild.members:
            #print("Checking user:", member.name)
            if not member.bot:  # Skip bots
                print("User: " + member.name)
                add_new_player(member)
    print(f"Initialized users in database from {len(bot.guilds)} guild(s)")

@bot.event
async def on_member_join(member):
    # People who join after the bot started get added straight away (before they had no inventory until the bot restarted)
    add_new_player(member)


# Roll, inventory, Character, battle, challenge, team, viewteam, recycle, help

# Create all character choices for autocomplete
all_characters = rChar + srChar + ssrChar + specialChar# + secretChar

# /char groups every version of a character together, like "abraize" -> r_abraize, r_abraize2, sr_abraize, ssr_abraize
# (the group is the dev name without the rarity at the start and any number at the end)
# groups shown as 1 character: ssr_jayden goes in with r_jaiden, and the limited characters are all in "Limited"
merged_groups = {"jayden": "jaiden", "scottie": "limited", "casey": "limited", "steven": "limited", "hazi": "limited", "sam": "limited", "aj": "limited"}
character_groups = {}
for char in all_characters:
    group = char.split("_", 1)[1].rstrip("0123456789")
    character_groups.setdefault(merged_groups.get(group, group), []).append(char)
character_group_choices = [app_commands.Choice(name=name.upper() if len(name) <= 2 else name.capitalize(), value=name) for name in character_groups]  # "AJ"
rarity_choices = [app_commands.Choice(name=rarity, value=rarity) for rarity in RARITY_ORDER if rarity != "SSSR"]  # secret characters can't be picked anyway

# Banners come from banners.py (the README's "Adding a new banner" part explains how to add one)
# They get checked here when the bot starts and any mistakes are printed in the console
BANNERS = loadBanners(all_characters)

# Items come from the "items" collection in MongoDB (the README's "Items" part explains how to add one)
# They get checked here when the bot starts and any mistakes are printed in the console
# If the collection is empty (a brand-new database) it gets filled with the starting items first
ITEMS = loadItems(db["items"])
STORE_ITEMS = [item for item in ITEMS if item["in_store"]]  # items with in_store = False (like Knife Noir) can't be bought

# The /daily rewards come from daily_rewards.py (the README's "Daily rewards" part explains them), mistakes are printed in the console
daily_helper.loadDailyRewards()

# Use abraizeEmbed as example for other characters
# HP attack and defense are integers
# evasion and accuracy are percentages

# each character will have an 8 length array that includes all attributes
# hp, atk, def, eva, acc, skill1, skill2, skill3
# the only exxception is that ssr characters will have an ultimate skill making it a 9 length array

def r_abraizeEmbed():
    embed = discord.Embed(title=characterTitles["r_abraize"], description="Abraize Masood", color=0x3f48cc)
    # add image from bannerGifs dict
    embed.set_image(url=bannerGifs["r_abraize_gif"])
    embed.add_field(name="HP:", value=characterAttributes["r_abraize"][0], inline=True)
    embed.add_field(name="ATK:", value=characterAttributes["r_abraize"][1], inline=True)
    embed.add_field(name="DEF:", value=characterAttributes["r_abraize"][2], inline=True)
    embed.add_field(name="EVA:", value=characterAttributes["r_abraize"][3], inline=True)
    embed.add_field(name="ACC:", value=characterAttributes["r_abraize"][4], inline=True)
    embed.add_field(name=characterAttributes["r_abraize"][5], value="Throws a mean right hook at the enemy.", inline=False)
    embed.add_field(name=characterAttributes["r_abraize"][6], value="Take a nap on the field, reducing self's evasion score to 0%. \nFor one turn, unable to attack or act. After said turn, gain a 15% atk and def buff to self for 2 turns.", inline=False)
    embed.add_field(name=characterAttributes["r_abraize"][7], value="Getting these done really lifted a weight off your chest. +5% acc boost for one turn.", inline=False)
    return embed

def r_abraize2Embed():
    embed = discord.Embed(title=characterTitles["r_abraize2"], description="Abraize Masood", color=0x3f48cc)
    embed.set_image(url=R_ABRAIZE2_GIF)
    embed.add_field(name="HP:", value=characterAttributes["r_abraize2"][0], inline=True)
    embed.add_field(name="ATK:", value=characterAttributes["r_abraize2"][1], inline=True)
    embed.add_field(name="DEF:", value=characterAttributes["r_abraize2"][2], inline=True)
    embed.add_field(name="EVA:", value=characterAttributes["r_abraize2"][3], inline=True)
    embed.add_field(name="ACC:", value=characterAttributes["r_abraize2"][4], inline=True)
    embed.add_field(name=characterAttributes["r_abraize2"][5], value="Throws a mean right hook at the enemy.", inline=False)
    embed.add_field(name=characterAttributes["r_abraize2"][6], value="Apply a +10% evasion buff to self for one turn, but cost 25 HP.", inline=False)
    embed.add_field(name=characterAttributes["r_abraize2"][7], value="Apply a 10% atk and def buff to all allies for 3 turns, cannot be used for 4 turns.", inline=False)
    return embed

def sr_abraizeEmbed():
    embed = discord.Embed(title=characterTitles["sr_abraize"], description="Abraize Masood", color=0x3f48cc)
    embed.set_image(url=SR_ABRAIZE_GIF)
    embed.add_field(name="HP:", value=characterAttributes["sr_abraize"][0], inline=True)
    embed.add_field(name="ATK:", value=characterAttributes["sr_abraize"][1], inline=True)
    embed.add_field(name="DEF:", value=characterAttributes["sr_abraize"][2], inline=True)
    embed.add_field(name="EVA:", value=characterAttributes["sr_abraize"][3], inline=True)
    embed.add_field(name="ACC:", value=characterAttributes["sr_abraize"][4], inline=True)
    embed.add_field(name=characterAttributes["sr_abraize"][5], value="Throws a mean right hook at the enemy.", inline=False)
    embed.add_field(name=characterAttributes["sr_abraize"][6], value="Applies a -15% accuracy debuff to one enemy.", inline=False)
    embed.add_field(name=characterAttributes["sr_abraize"][7], value="Attempt to travel back in time without being doomed. Has an 85% chance of doing nothing. 15% chance that all allies are healed by 25% of their max HP and all allies atk is buffed by 20% for two turns.", inline=False)
    return embed

def ssr_abraizeEmbed():
    embed = discord.Embed(title=characterTitles["ssr_abraize"], description="Abraize Masood", color=0x3f48cc)
    embed.set_image(url=SSR_ABRAIZE_GIF)
    embed.add_field(name="HP:", value=characterAttributes["ssr_abraize"][0], inline=True)
    embed.add_field(name="ATK:", value=characterAttributes["ssr_abraize"][1], inline=True)
    embed.add_field(name="DEF:", value=characterAttributes["ssr_abraize"][2], inline=True)
    embed.add_field(name="EVA:", value=characterAttributes["ssr_abraize"][3], inline=True)
    embed.add_field(name="ACC:", value=characterAttributes["ssr_abraize"][4], inline=True)
    embed.add_field(name=characterAttributes["ssr_abraize"][5], value="Accelerate yourself to punch the opponent. Applies one stack of 'Accelerated' state to self. Gain +10% atk for every consecutive 'Accelerated' state with a maximum of +100% atk. All 'Accelerated' stacks are removed when using another move.", inline=False)
    embed.add_field(name=characterAttributes["ssr_abraize"][6], value="Apply a +5% acc bonus, +40% atk bonus, and +15% def bonus to all allies for one turn and allows you to immediately take another turn. Cannot be used for another 5 turns.", inline=False)
    embed.add_field(name=characterAttributes["ssr_abraize"][7], value="Revert all party member's stats to the state they were in during the prior turn. Cannot be used for another 3 turns.", inline=False)
    embed.add_field(name=characterAttributes["ssr_abraize"][8], value="Your status as an anchor of time and your experience lends you well to combat. Turn back the wheels of time to make everything right again. Applies debuff nullification (cannot be debuffed) and a +50% atk bonus to all allies for 5 turns. Heals all allies for 250 HP. Cannot be used again.", inline=False)
    return embed

def r_treyEmbed():
    embed = discord.Embed(title=characterTitles["r_trey"], description="Treyvaughn Lewis", color=0x3f48cc)
    embed.set_image(url=R_TREY_GIF)
    embed.add_field(name="HP:", value=characterAttributes["r_trey"][0], inline=True)
    embed.add_field(name="ATK:", value=characterAttributes["r_trey"][1], inline=True)
    embed.add_field(name="DEF:", value=characterAttributes["r_trey"][2], inline=True)
    embed.add_field(name="EVA:", value=characterAttributes["r_trey"][3], inline=True)
    embed.add_field(name="ACC:", value=characterAttributes["r_trey"][4], inline=True)
    embed.add_field(name=characterAttributes["r_trey"][5], value="Throws a mean right hook at the enemy.", inline=False)
    embed.add_field(name=characterAttributes["r_trey"][6], value="Apply a one time +10% eva buff to self for one turn. Can be used again after 2 turns", inline=False)
    embed.add_field(name=characterAttributes["r_trey"][7], value="Throws cheesy fries at one enemy of choice, applies Burn on them for one turn. 70% chance to hit", inline=False)
    return embed

def sr_treyEmbed():
    embed = discord.Embed(title=characterTitles["sr_trey"], description="Treyvaughn Lewis", color=0x3f48cc)
    embed.set_image(url=SR_TREY_GIF)
    embed.add_field(name="HP:", value=characterAttributes["sr_trey"][0], inline=True)
    embed.add_field(name="ATK:", value=characterAttributes["sr_trey"][1], inline=True)
    embed.add_field(name="DEF:", value=characterAttributes["sr_trey"][2], inline=True)
    embed.add_field(name="EVA:", value=characterAttributes["sr_trey"][3], inline=True)
    embed.add_field(name="ACC:", value=characterAttributes["sr_trey"][4], inline=True)
    embed.add_field(name=characterAttributes["sr_trey"][5], value="Throws a mean right hook at the enemy.", inline=False)
    embed.add_field(name=characterAttributes["sr_trey"][6], value="Applies a -10% acc debuff to all opponents for one turn.", inline=False)
    embed.add_field(name=characterAttributes["sr_trey"][7], value="The horrorterrors beckon. Give a +10% acc boost to all allies for 2 turns. Cannot be used again for 1 turn.", inline=False)
    return embed

def ssr_treyEmbed():
    embed = discord.Embed(title=characterTitles["ssr_trey"], description="Treyvaughn Lewis", color=0x3f48cc)
    embed.set_image(url=SSR_TREY_GIF)
    embed.add_field(name="HP:", value=characterAttributes["ssr_trey"][0], inline=True)
    embed.add_field(name="ATK:", value=characterAttributes["ssr_trey"][1], inline=True)
    embed.add_field(name="DEF:", value=characterAttributes["ssr_trey"][2], inline=True)
    embed.add_field(name="EVA:", value=characterAttributes["ssr_trey"][3], inline=True)
    embed.add_field(name="ACC:", value=characterAttributes["ssr_trey"][4], inline=True)
    embed.add_field(name=characterAttributes["ssr_trey"][5], value="Fling a doohickey of pure void at the enemy. It's a ranged attack, so a Void Spot swallows it.", inline=False)
    embed.add_field(name=characterAttributes["ssr_trey"][6], value="Add a +100% eva buff and +10% acc buff to self for one turn. Performs a stabbing attack on one enemy that deals 80 + 5% of their max hp as true damage. Cannot be used for 2 turns.", inline=False)
    embed.add_field(name=characterAttributes["ssr_trey"][7], value="Redistribute the void into those around you. +50% eva buff to all other allies for 3 turns, but draws attacks to you for one turn. Cannot be used again for 4 turns.", inline=False)
    embed.add_field(name=characterAttributes["ssr_trey"][8], value="Nothing can't be seen, right? Centering all of the void you control into one spot should be able to create a concentrated spot of nothing, a nothing so strong that no thing can escape it. Create a miniature \"void spot\" that stays on the battle for 3 turns. When on the stage, all ranged attacks automatically miss. For each ranged attack performed, the power grows by 50%. After every turn, power grows by 100%. At the end of 3 turns, deals the combined percentage of atk to all enemies in one burst. Cannot be used again.", inline=False)
    return embed

def r_noahEmbed():
    embed = discord.Embed(title=characterTitles["r_noah"], description="Noah Cave", color=0x3f48cc)
    embed.set_image(url=R_NOAH_GIF)
    embed.add_field(name="HP:", value=characterAttributes["r_noah"][0], inline=True)
    embed.add_field(name="ATK:", value=characterAttributes["r_noah"][1], inline=True)
    embed.add_field(name="DEF:", value=characterAttributes["r_noah"][2], inline=True)
    embed.add_field(name="EVA:", value=characterAttributes["r_noah"][3], inline=True)
    embed.add_field(name="ACC:", value=characterAttributes["r_noah"][4], inline=True)
    embed.add_field(name=characterAttributes["r_noah"][5], value="Throws a mean right hook at the enemy.", inline=False)
    embed.add_field(name=characterAttributes["r_noah"][6], value="Send an annoying text message to one enemy, applying a -5% acc debuff to them.", inline=False)
    embed.add_field(name=characterAttributes["r_noah"][7], value="Apply \"Interfere\" state to self permanently until exhausted. \"Interfere\" state allows a 50% chance of an incoming enemy attack to be negated one time before the state is exhausted and removed from self. Can only be used again after 2 turns.", inline=False)
    return embed

def sr_noahEmbed():
    embed = discord.Embed(title=characterTitles["sr_noah"], description="Noah Cave", color=0x3f48cc)
    embed.set_image(url=R_NOAH2_GIF)
    embed.add_field(name="HP:", value=characterAttributes["sr_noah"][0], inline=True)
    embed.add_field(name="ATK:", value=characterAttributes["sr_noah"][1], inline=True)
    embed.add_field(name="DEF:", value=characterAttributes["sr_noah"][2], inline=True)
    embed.add_field(name="EVA:", value=characterAttributes["sr_noah"][3], inline=True)
    embed.add_field(name="ACC:", value=characterAttributes["sr_noah"][4], inline=True)
    embed.add_field(name=characterAttributes["sr_noah"][5], value="Order in the court! Bring the gavel down on one enemy.", inline=False)
    embed.add_field(name=characterAttributes["sr_noah"][6], value="Apply a -15% acc debuff to all enemies and draw all attacks to self for one turn.", inline=False)
    embed.add_field(name=characterAttributes["sr_noah"][7], value="Make all team members immune to damage for this turn. Cannot be used again for 3 turns.", inline=False)
    return embed

def r_freeman2Embed():
    embed = discord.Embed(title=characterTitles["r_freeman2"], description="Freeman", color=0x3f48cc)
    if R_FREEMAN2_GIF:  # empty until the gif link is added in utils.py
        embed.set_image(url=R_FREEMAN2_GIF)
    embed.add_field(name="HP:", value=characterAttributes["r_freeman2"][0], inline=True)
    embed.add_field(name="ATK:", value=characterAttributes["r_freeman2"][1], inline=True)
    embed.add_field(name="DEF:", value=characterAttributes["r_freeman2"][2], inline=True)
    embed.add_field(name="EVA:", value=characterAttributes["r_freeman2"][3], inline=True)
    embed.add_field(name="ACC:", value=characterAttributes["r_freeman2"][4], inline=True)
    embed.add_field(name=characterAttributes["r_freeman2"][5], value="Slap the enemy while running past them.", inline=False)
    embed.add_field(name=characterAttributes["r_freeman2"][6], value="Start hauling ass away from your opponent, skipping your attack this turn, but give a +35% eva buff to self for this turn. Cannot be used for another 1 turn.", inline=False)
    embed.add_field(name=characterAttributes["r_freeman2"][7], value="Run at your enemies for a charging tackle! 45% chance to hit for 45 damage and stun the enemy for a turn! If missed, take 15 damage to self.", inline=False)
    return embed

def ssr_caseyEmbed():
    embed = discord.Embed(title=characterTitles["ssr_casey"], description="Casey", color=0x3f48cc)
    if SSR_CASEY_GIF:  # empty until the gif link is added in utils.py
        embed.set_image(url=SSR_CASEY_GIF)
    embed.add_field(name="HP:", value=characterAttributes["ssr_casey"][0], inline=True)
    embed.add_field(name="ATK:", value=characterAttributes["ssr_casey"][1], inline=True)
    embed.add_field(name="DEF:", value=characterAttributes["ssr_casey"][2], inline=True)
    embed.add_field(name="EVA:", value=characterAttributes["ssr_casey"][3], inline=True)
    embed.add_field(name="ACC:", value=characterAttributes["ssr_casey"][4], inline=True)
    embed.add_field(name=characterAttributes["ssr_casey"][5], value="Throw your music box at an opponent (ranged attack). If the enemy has an accuracy debuff, this attack deals 100% more damage.", inline=False)
    embed.add_field(name=characterAttributes["ssr_casey"][6], value="Wind your music box and play a nice tune to one other ally. They gain a +15% acc buff and a 33% critical chance (1.5x damage) for one turn. Cannot be used again for 2 turns.", inline=False)
    embed.add_field(name=characterAttributes["ssr_casey"][7], value="Focus your light energy into one other ally. Casey remembers the next attack they use as their \"Melody\", and the next time they use that same move, it deals 50% more damage. Cannot be used on an ally that already has Refrain.", inline=False)
    embed.add_field(name=characterAttributes["ssr_casey"][8], value="Only usable after a minimum of 4 turns. The music box opens and releases a gleaming light that envelops all allies on the field. All debuffs on the party are reversed for the rest of their duration, and the next hit each ally lands is a guaranteed critical hit. Cannot be used again.", inline=False)
    return embed

def ssr_stevenEmbed():
    embed = discord.Embed(title=characterTitles["ssr_steven"], description="Steven", color=0x3f48cc)
    if SSR_STEVEN_GIF:  # empty until the gif link is added in utils.py
        embed.set_image(url=SSR_STEVEN_GIF)
    embed.add_field(name="HP:", value=characterAttributes["ssr_steven"][0], inline=True)
    embed.add_field(name="ATK:", value=characterAttributes["ssr_steven"][1], inline=True)
    embed.add_field(name="DEF:", value=characterAttributes["ssr_steven"][2], inline=True)
    embed.add_field(name="EVA:", value=characterAttributes["ssr_steven"][3], inline=True)
    embed.add_field(name="ACC:", value=characterAttributes["ssr_steven"][4], inline=True)
    embed.add_field(name=characterAttributes["ssr_steven"][5], value="Swipe at an enemy in a fit of wrath. The enemy that was hit gains a +15% atk buff, but also a -15% acc debuff, for 2 turns.", inline=False)
    embed.add_field(name=characterAttributes["ssr_steven"][6], value="Apply a -50% def debuff and a +50% atk buff to self for 2 turns, then charge forward and crash through the enemies, dealing your atk as damage to all enemies.", inline=False)
    embed.add_field(name=characterAttributes["ssr_steven"][7], value="Enrage the enemies with your stupid bullshit, drawing all attacks to yourself with a -75% def debuff for 1 turn. The % of your max HP you lost is then converted into an atk buff for yourself for 2 turns. Cannot be used for another 3 turns.", inline=False)
    embed.add_field(name=characterAttributes["ssr_steven"][8], value="Only usable after a minimum of 3 turns. All damage dealt by your team's moves during the last turn are reopened onto the same enemies (status effects are not repeated), and 2 stacks of bleed are applied to every enemy. Cannot be used again.", inline=False)
    return embed

def ssr_haziEmbed():
    embed = discord.Embed(title=characterTitles["ssr_hazi"], description="Hazi", color=0x3f48cc)
    if SSR_HAZI_GIF:  # empty until the gif link is added in utils.py
        embed.set_image(url=SSR_HAZI_GIF)
    embed.add_field(name="HP:", value=characterAttributes["ssr_hazi"][0], inline=True)
    embed.add_field(name="ATK:", value=characterAttributes["ssr_hazi"][1], inline=True)
    embed.add_field(name="DEF:", value=characterAttributes["ssr_hazi"][2], inline=True)
    embed.add_field(name="EVA:", value=characterAttributes["ssr_hazi"][3], inline=True)
    embed.add_field(name="ACC:", value=characterAttributes["ssr_hazi"][4], inline=True)
    embed.add_field(name=characterAttributes["ssr_hazi"][5], value="Slash at an enemy, dealing 1.7x damage if they have \"Grudge\". Passive: the last enemy to hit you gains \"Grudge\" through the next turn. An enemy with \"Grudge\" has -15% atk and acc when it attacks you.", inline=False)
    embed.add_field(name=characterAttributes["ssr_hazi"][6], value="Grant every team member, including yourself, a barrier equal to 15% of your max HP for 2 turns. If an attack breaks a barrier, use Retaliatory Slash on the enemy who broke it (only once per attack, bleed and burn don't count).", inline=False)
    embed.add_field(name=characterAttributes["ssr_hazi"][7], value="Pick a teammate and stand in front of them for 2 turns: their single target attacks hit you instead. You enter the \"Retribution\" stance, skipping your turns. 50% of the damage you take (aimed at you or at them) is stored as \"Rage\" instead, and your next Retaliatory Slash deals all of it on top of its damage. Cannot be used for another 3 turns.", inline=False)
    embed.add_field(name=characterAttributes["ssr_hazi"][8], value="Only usable after a minimum of 4 turns. Let loose your wrath and enter \"Rage\" for 3 turns: +15% atk and def, a 50 HP barrier (stacks with Defiance) and +10% atk for every different debuff on you. All enemies gain \"Grudge\" for 1 turn. While in Rage you can only use Retaliatory Slash, and you counter the first attack each enemy lands on you every turn with it. Cannot be used again.", inline=False)
    return embed

def ssr_samEmbed():
    embed = discord.Embed(title=characterTitles["ssr_sam"], description="Sam", color=0x3f48cc)
    if SSR_SAM_GIF:  # empty until the gif link is added in utils.py
        embed.set_image(url=SSR_SAM_GIF)
    embed.add_field(name="HP:", value=characterAttributes["ssr_sam"][0], inline=True)
    embed.add_field(name="ATK:", value=characterAttributes["ssr_sam"][1], inline=True)
    embed.add_field(name="DEF:", value=characterAttributes["ssr_sam"][2], inline=True)
    embed.add_field(name="EVA:", value=characterAttributes["ssr_sam"][3], inline=True)
    embed.add_field(name="ACC:", value=characterAttributes["ssr_sam"][4], inline=True)
    embed.add_field(name=characterAttributes["ssr_sam"][5], value="Basic attack. Applies \"Indecision\" to the enemy for 2 turns (stacks up to 3). Each stack gives the enemy a 10% chance to become confused and not attack on its turn.", inline=False)
    embed.add_field(name=characterAttributes["ssr_sam"][6], value="Give the whole team 50% debuff resistance for 3 turns: debuffs from enemies reduce stats by half as much (a -50% def debuff only does -25%) and bleed and burn deal half the damage. Cannot be used for another 4 turns.", inline=False)
    embed.add_field(name=characterAttributes["ssr_sam"][7], value="Enter a counter stance for 2 turns, skipping your turns. While in it, debuffs on the team are halved like Mind Palace, bleed and burn deal no damage to you, and every attack that lands on you is countered with Cranial Cutter. Cannot be used for another 3 turns.", inline=False)
    embed.add_field(name=characterAttributes["ssr_sam"][8], value="The enemies take their turn right now with +15% atk, interrupting your team's turn. In exchange, all debuffs on the team are cleared (including the ones from that enemy turn), every buff on the team becomes 1.5x as strong, and the whole team can't be debuffed for 3 turns. Then your team starts its turn again from the first slot. Cannot be used again.", inline=False)
    return embed

def ssr_ajEmbed():
    embed = discord.Embed(title=characterTitles["ssr_aj"], description="AJ", color=0x3f48cc)
    if SSR_AJ_GIF:  # empty until the gif link is added in utils.py
        embed.set_image(url=SSR_AJ_GIF)
    embed.add_field(name="HP:", value=characterAttributes["ssr_aj"][0], inline=True)
    embed.add_field(name="ATK:", value=characterAttributes["ssr_aj"][1], inline=True)
    embed.add_field(name="DEF:", value=characterAttributes["ssr_aj"][2], inline=True)
    embed.add_field(name="EVA:", value=characterAttributes["ssr_aj"][3], inline=True)
    embed.add_field(name="ACC:", value=characterAttributes["ssr_aj"][4], inline=True)
    embed.add_field(name=characterAttributes["ssr_aj"][5], value="Basic attack. If it hits, gain \"Lifeforce\" for 2 turns: at the end of every turn, the ally with the lowest % of their HP heals 5% of their max HP.", inline=False)
    embed.add_field(name=characterAttributes["ssr_aj"][6], value="Draw all attacks to yourself for this turn. 75% of the damage you take is split evenly between your allies as healing, and you only take the other 25%. Cannot be used for another 2 turns.", inline=False)
    embed.add_field(name=characterAttributes["ssr_aj"][7], value="Regenerate 15% of your max HP every turn and gain a 15% def buff for 3 turns. Cannot be used for another 4 turns.", inline=False)
    embed.add_field(name=characterAttributes["ssr_aj"][8], value="Apply \"Rooted\" (-50% eva) to all enemies for 3 turns. Give your whole team \"Thorns\" for 3 turns: 10% of the damage of every attack that hits them is reflected back onto the attacker. Your team regenerates 15% of their max HP every turn for 3 turns (45% in total). An ally below 10% HP is instead healed 50% of their max HP right away, without the regeneration. Cannot be used again.", inline=False)
    return embed

def sr_binktopEmbed():
    embed = discord.Embed(title=characterTitles["sr_binktop"], description="Binktop", color=0x3f48cc)
    if SR_BINKTOP_GIF:  # empty until the gif link is added in utils.py
        embed.set_image(url=SR_BINKTOP_GIF)
    embed.add_field(name="HP:", value=characterAttributes["sr_binktop"][0], inline=True)
    embed.add_field(name="ATK:", value=characterAttributes["sr_binktop"][1], inline=True)
    embed.add_field(name="DEF:", value=characterAttributes["sr_binktop"][2], inline=True)
    embed.add_field(name="EVA:", value=characterAttributes["sr_binktop"][3], inline=True)
    embed.add_field(name="ACC:", value=characterAttributes["sr_binktop"][4], inline=True)
    embed.add_field(name=characterAttributes["sr_binktop"][5], value="Swipe two times with your trusty Virusword, with each swipe dealing 75% of your atk stat, but having a 15% chance of applying \"Code Rot\" (-10% atk for 2 turns) to the enemy!", inline=False)
    embed.add_field(name=characterAttributes["sr_binktop"][6], value="Hold up your shield and ready yourself to parry, you may also choose an ally to defend, gaining a 75% def boost for this turn. If an attack lands on Binktop during his parry, automatically activate Viruslash on whichever enemy landed the hit. Cannot be used for another 3 turns.", inline=False)
    embed.add_field(name=characterAttributes["sr_binktop"][7], value="Binktop channels his full McAfee Virus Protection Power into his sword for 2 turns. If he is hit, his focus is lost, and the power is lost. If allowed to channel for 2 turns, Binktop unleashes a devastating slash, dealing 265 damage + 7.5% max hp damage to an enemy. After this, Binktop is stunned for one turn. Cannot be used for another 6 turns.", inline=False)
    return embed

def r_homestuckEmbed():
    embed = discord.Embed(title=characterTitles["r_homestuck"], description="Homestuck", color=0x3f48cc)
    if R_HOMESTUCK_GIF:  # empty until the gif link is added in utils.py
        embed.set_image(url=R_HOMESTUCK_GIF)
    embed.add_field(name="HP:", value=characterAttributes["r_homestuck"][0], inline=True)
    embed.add_field(name="ATK:", value=characterAttributes["r_homestuck"][1], inline=True)
    embed.add_field(name="DEF:", value=characterAttributes["r_homestuck"][2], inline=True)
    embed.add_field(name="EVA:", value=characterAttributes["r_homestuck"][3], inline=True)
    embed.add_field(name="ACC:", value=characterAttributes["r_homestuck"][4], inline=True)
    embed.add_field(name=characterAttributes["r_homestuck"][5], value="Throws a mean right hook at the enemy.", inline=False)
    embed.add_field(name=characterAttributes["r_homestuck"][6], value="Draw all enemy attacks to self for one turn, and increase defense by 5 for this turn as well.", inline=False)
    embed.add_field(name=characterAttributes["r_homestuck"][7], value="Skips the enemy turn, but deals 10% of every other team member's hp. Cannot be used again for 2 turns.", inline=False)
    return embed

def r_maxEmbed():
    embed = discord.Embed(title=characterTitles["r_max"], description="Max Yakuvobich", color=0x3f48cc)
    if R_MAX_GIF:  # empty until the gif link is added in utils.py
        embed.set_image(url=R_MAX_GIF)
    embed.add_field(name="HP:", value=characterAttributes["r_max"][0], inline=True)
    embed.add_field(name="ATK:", value=characterAttributes["r_max"][1], inline=True)
    embed.add_field(name="DEF:", value=characterAttributes["r_max"][2], inline=True)
    embed.add_field(name="EVA:", value=characterAttributes["r_max"][3], inline=True)
    embed.add_field(name="ACC:", value=characterAttributes["r_max"][4], inline=True)
    embed.add_field(name=characterAttributes["r_max"][5], value="Throws a mean right hook at the enemy.", inline=False)
    embed.add_field(name=characterAttributes["r_max"][6], value="Restore 25 hp to self, but your next attack is guaranteed to miss.", inline=False)
    embed.add_field(name=characterAttributes["r_max"][7], value="Choose one ally to bestow a 25% boost to all stats for one turn. Cannot be used for 2 turns.", inline=False)
    return embed

def r_jaidenEmbed():
    embed = discord.Embed(title=characterTitles["r_jaiden"], description="Jaiden Ceballos", color=0x3f48cc)
    if R_JAIDEN_GIF:  # empty until the gif link is added in utils.py
        embed.set_image(url=R_JAIDEN_GIF)
    embed.add_field(name="HP:", value=characterAttributes["r_jaiden"][0], inline=True)
    embed.add_field(name="ATK:", value=characterAttributes["r_jaiden"][1], inline=True)
    embed.add_field(name="DEF:", value=characterAttributes["r_jaiden"][2], inline=True)
    embed.add_field(name="EVA:", value=characterAttributes["r_jaiden"][3], inline=True)
    embed.add_field(name="ACC:", value=characterAttributes["r_jaiden"][4], inline=True)
    embed.add_field(name=characterAttributes["r_jaiden"][5], value="Throws a mean right hook at the enemy.", inline=False)
    embed.add_field(name=characterAttributes["r_jaiden"][6], value="Throw an adjacent packaging box at an enemy (ranged attack). Depending on what is inside, deal different damages", inline=False)
    embed.add_field(name=characterAttributes["r_jaiden"][7], value="Commit a teammate and fuck to hit the damn opponent.", inline=False)
    return embed

def r_freemanEmbed():
    embed = discord.Embed(title=characterTitles["r_freeman"], description="Freeman", color=0x3f48cc)
    embed.set_image(url=R_FREEMAN_GIF)
    embed.add_field(name="HP:", value=characterAttributes["r_freeman"][0], inline=True)
    embed.add_field(name="ATK:", value=characterAttributes["r_freeman"][1], inline=True)
    embed.add_field(name="DEF:", value=characterAttributes["r_freeman"][2], inline=True)
    embed.add_field(name="EVA:", value=characterAttributes["r_freeman"][3], inline=True)
    embed.add_field(name="ACC:", value=characterAttributes["r_freeman"][4], inline=True)
    embed.add_field(name=characterAttributes["r_freeman"][5], value="Bitch slap the opponent with your weak arm.", inline=False)
    embed.add_field(name=characterAttributes["r_freeman"][6], value="Apply a 3% eva buff to all allies for 1 turn.", inline=False)
    embed.add_field(name=characterAttributes["r_freeman"][7], value="Apply a temporary +10% atk buff to self and deal damage to one opponent. The damage dealt is then subtracted from your hp.", inline=False)
    return embed

def sr_freemanEmbed():
    embed = discord.Embed(title=characterTitles["sr_freeman"], description="Freeman", color=0x3f48cc)
    embed.set_image(url=SR_FREEMAN_GIF)
    embed.add_field(name="HP:", value=characterAttributes["sr_freeman"][0], inline=True)
    embed.add_field(name="ATK:", value=characterAttributes["sr_freeman"][1], inline=True)
    embed.add_field(name="DEF:", value=characterAttributes["sr_freeman"][2], inline=True)
    embed.add_field(name="EVA:", value=characterAttributes["sr_freeman"][3], inline=True)
    embed.add_field(name="ACC:", value=characterAttributes["sr_freeman"][4], inline=True)
    embed.add_field(name=characterAttributes["sr_freeman"][5], value="Nobody expects a good clocking from a gun.", inline=False)
    embed.add_field(name=characterAttributes["sr_freeman"][6], value="35% chance that the safety was left off, dealing 45 damage + 5% of the enemy's current hp. 65% chance of the safety being on, in which case he throws the gun at the enemy, dealing 15 damage. Cannot be used for another 1 turn.", inline=False)
    embed.add_field(name=characterAttributes["sr_freeman"][7], value="Apply \"Nervous\" state to self. As long as self has \"Nervous\" state, apply a 25% chance that each attack made by an enemy can be interrupted (similar to R Noah). When an attack is interrupted, attempt to Shoot the attacking enemy.", inline=False)
    return embed

def r_stephenEmbed():
    embed = discord.Embed(title=characterTitles["r_stephen"], description="Stephen Goraynov", color=0x3f48cc)
    embed.set_image(url=R_STEPHEN_GIF)
    embed.add_field(name="HP:", value=characterAttributes["r_stephen"][0], inline=True)
    embed.add_field(name="ATK:", value=characterAttributes["r_stephen"][1], inline=True)
    embed.add_field(name="DEF:", value=characterAttributes["r_stephen"][2], inline=True)
    embed.add_field(name="EVA:", value=characterAttributes["r_stephen"][3], inline=True)
    embed.add_field(name="ACC:", value=characterAttributes["r_stephen"][4], inline=True)
    embed.add_field(name=characterAttributes["r_stephen"][5], value="Kick the shit out of one enemy.", inline=False)
    embed.add_field(name=characterAttributes["r_stephen"][6], value="Light your BALLER CIGARETTE, drawing everyone's attention towards you. Applies \"Baller\" status to self for 3 turns. If hit during \"Baller\" status, remove one stack.", inline=False)
    embed.add_field(name=characterAttributes["r_stephen"][7], value="Add +5% atk bonus for one turn per each \"Baller\" status self has.", inline=False)
    return embed

def sr_stephenEmbed():
    embed = discord.Embed(title=characterTitles["sr_stephen"], description="Stephen Goraynov", color=0x3f48cc)
    embed.set_image(url=SR_STEPHEN_GIF)
    embed.add_field(name="HP:", value=characterAttributes["sr_stephen"][0], inline=True)
    embed.add_field(name="ATK:", value=characterAttributes["sr_stephen"][1], inline=True)
    embed.add_field(name="DEF:", value=characterAttributes["sr_stephen"][2], inline=True)
    embed.add_field(name="EVA:", value=characterAttributes["sr_stephen"][3], inline=True)
    embed.add_field(name="ACC:", value=characterAttributes["sr_stephen"][4], inline=True)
    embed.add_field(name=characterAttributes["sr_stephen"][5], value="Kick the shit out of an enemy.", inline=False)
    embed.add_field(name=characterAttributes["sr_stephen"][6], value="Begin \"Considering\" if it is worth it to intervene.", inline=False)
    embed.add_field(name=characterAttributes["sr_stephen"][7], value="Converts each stack of \"Considering\" into +10 damage and then attacks one enemy.", inline=False)
    return embed

def ssr_jaydenEmbed():
    embed = discord.Embed(title=characterTitles["ssr_jayden"], description="Jayden Ceballos", color=0x3f48cc)
    embed.set_image(url=SSR_JAYDEN_GIF)
    embed.add_field(name="HP:", value=characterAttributes["ssr_jayden"][0], inline=True)
    embed.add_field(name="ATK:", value=characterAttributes["ssr_jayden"][1], inline=True)
    embed.add_field(name="DEF:", value=characterAttributes["ssr_jayden"][2], inline=True)
    embed.add_field(name="EVA:", value=characterAttributes["ssr_jayden"][3], inline=True)
    embed.add_field(name="ACC:", value=characterAttributes["ssr_jayden"][4], inline=True)
    embed.add_field(name=characterAttributes["ssr_jayden"][5], value="Distort the space around you, dealing 50% of your atk as damage to all enemies.", inline=False)
    embed.add_field(name=characterAttributes["ssr_jayden"][6], value="Leverage your dreadful reputation as the Butler of Ill Repute. -30% acc for all enemies. Cannot be used for another 2 turns.", inline=False)
    embed.add_field(name=characterAttributes["ssr_jayden"][7], value="33% chance to buff all allies atk and def by 20%, 33% chance to debuff all enemies atk and def by 20%, 33% chance to deal 1 hp of damage to self.", inline=False)
    embed.add_field(name=characterAttributes["ssr_jayden"][8], value="With the power of creation on your side, it is your sworn duty to bring about its influence in this world. It is your job to decrease the space between you and your allies, and to increase the space between your allies and your enemies. Apply \"Warped\" status (-25% acc penalty, -35% max hp, -25% def) to all enemies for the next 5 turns. Cannot be used again.", inline=False)
    return embed

def sr_homestuckEmbed():
    embed = discord.Embed(title=characterTitles["sr_homestuck"], description="Homestuck", color=0x3f48cc)
    embed.set_image(url=SR_HOMESTUCK_GIF)
    embed.add_field(name="HP:", value=characterAttributes["sr_homestuck"][0], inline=True)
    embed.add_field(name="ATK:", value=characterAttributes["sr_homestuck"][1], inline=True)
    embed.add_field(name="DEF:", value=characterAttributes["sr_homestuck"][2], inline=True)
    embed.add_field(name="EVA:", value=characterAttributes["sr_homestuck"][3], inline=True)
    embed.add_field(name="ACC:", value=characterAttributes["sr_homestuck"][4], inline=True)
    embed.add_field(name=characterAttributes["sr_homestuck"][5], value="Roll a die! Deal damage in increments of 10 based on what you get!", inline=False)
    embed.add_field(name=characterAttributes["sr_homestuck"][6], value="Apply a -15% atk debuff to one random ally for one turn, provide a +15% atk buff to self for one turn.", inline=False)
    embed.add_field(name=characterAttributes["sr_homestuck"][7], value="Apply a -100% acc penalty to all enemies and a +100% acc bonus to all allies for one turn. Cannot be used again for 5 turns.", inline=False)
    return embed

def ssr_scottieEmbed():
    embed = discord.Embed(title=characterTitles["ssr_scottie"], description="Scottie Jenkins", color=0x3f48cc)
    embed.set_image(url=SSR_SCOTTIE_GIF)
    embed.add_field(name="HP:", value=characterAttributes["ssr_scottie"][0], inline=True)
    embed.add_field(name="ATK:", value=characterAttributes["ssr_scottie"][1], inline=True)
    embed.add_field(name="DEF:", value=characterAttributes["ssr_scottie"][2], inline=True)
    embed.add_field(name="EVA:", value=characterAttributes["ssr_scottie"][3], inline=True)
    embed.add_field(name="ACC:", value=characterAttributes["ssr_scottie"][4], inline=True)
    embed.add_field(name=characterAttributes["ssr_scottie"][5], value="Unique Property is that the attack is unaffected by accuracy debuffs and is guaranteed to connect, Low Damage and If used twice applies a doom mark", inline=False)
    embed.add_field(name=characterAttributes["ssr_scottie"][6], value="Debuff targets all enemies by reducing accuracy and damage on all enemies for 3 turns. Accuracy and damage reduction scale for the amount of doom marks an enemy has. All doom marks are consumed and removed upon use", inline=False)
    embed.add_field(name=characterAttributes["ssr_scottie"][7], value="Redirects enemies to attack Scottie for 2 turns Damage reduction 30% Each successfull attack landed on Scottie inflicts 1 doom mark to the assailant (If an enemy does a single strong hit only one mark will apply, but if an enemy does a barrage; the amount of marks will follow accordingly) 1x12=1 mark 3x4=3 marks If Scottie is to die during martyrdom the doom marks that were already applied will explode dealing major damage to enemies. Cannot be used for another 2 turns.", inline=False)
    embed.add_field(name=characterAttributes["ssr_scottie"][8], value="Only usable after a minimum of 3 turns and if the total amount of doom makes on the field is 5 Choose an enemy. For 3 turns that enemy will lose all sense of will and reason Causing a chance event for each turn applied 33% chance for an enemy to harm itself 33% chance for an enemy to attack on of its allies 33% chance for an enemy to lay motionless allowing all attack done to them be guaranteed to land", inline=False)
    return embed

def sssr_maxEmbed():
    embed = discord.Embed(title=characterTitles["sssr_max"], description="???", color=0x000000)
    embed.set_image(url=SSSR_MAX_GIF)
    embed.add_field(name="HP:", value=characterAttributes["sssr_max"][0], inline=True)
    embed.add_field(name="ATK:", value=characterAttributes["sssr_max"][1], inline=True)
    embed.add_field(name="DEF:", value=characterAttributes["sssr_max"][2], inline=True)
    embed.add_field(name="EVA:", value=characterAttributes["sssr_max"][3], inline=True)
    embed.add_field(name="ACC:", value=characterAttributes["sssr_max"][4], inline=True)
    embed.add_field(name=characterAttributes["sssr_max"][5], value="???", inline=False)
    embed.add_field(name=characterAttributes["sssr_max"][6], value="???", inline=False)
    embed.add_field(name=characterAttributes["sssr_max"][7], value="???", inline=False)
    embed.add_field(name=characterAttributes["sssr_max"][8], value="???", inline=False)
    embed.add_field(name="Lore:", value="An entity beyond comprehension. Its true nature is unknown.", inline=False)
    return embed


# A player's first SSR: someone who has never had an SSR gets one for sure on their PITY_ROLLS-th roll, once in their whole game.
# It is never mentioned anywhere in Discord, the SSR looks like any other pull. Saved on the player's inventory document:
# "pity_rolls" = their rolls without an SSR so far, "pity_done" = true once it is over for them (they got an SSR in any way,
# or they already owned one when this started), then it never happens for them again
PITY_ROLLS = 250
HIGH_RARITIES = ("SSR", "SSSR")


def apply_pity(user_data, banner, rolled):
    """Turns the roll that reaches PITY_ROLLS into a random SSR of this banner (a banner without SSRs can't give one, the next
    roll on one that has them does). Changes rolled in place and returns what to $set on the player."""
    if user_data.get("pity_done"):
        return {}
    if any(getRarity(char) in HIGH_RARITIES and count > 0 for char, count in user_data.get("inventory", {}).items()):
        return {"pity_done": True}
    count = user_data.get("pity_rolls", 0)
    for index, char in enumerate(rolled):
        if getRarity(char) in HIGH_RARITIES:
            return {"pity_done": True}
        count += 1
        if count >= PITY_ROLLS and banner["rates"].get("SSR") and banner["pools"]["SSR"]:
            rolled[index] = random.choice(banner["pools"]["SSR"])
            return {"pity_done": True}
    return {"pity_rolls": count}


def close_pity_for_ssr_owners():
    """Players who own an SSR never get apply_pity's SSR (runs when the bot starts)."""
    owns_one = [{f"inventory.{char}": {"$gte": 1}} for char in characterTitles if getRarity(char) in HIGH_RARITIES]
    inventory_collection.update_many({"pity_done": {"$ne": True}, "$or": owns_one}, {"$set": {"pity_done": True}})


def roll_character(banner: dict) -> str:
    # The banner (from banners.py) says how likely each rarity is and which characters it has
    # Inside a rarity every character has the same chance
    return pickCharacter(banner)


# Suggestions while typing a banner name in /roll and /banner
# (reads banners.py live, so new banners show up after a restart without needing /syncapp)
async def banner_autocomplete(interaction: discord.Interaction, current: str):
    typed = current.strip().lower()
    return [
        app_commands.Choice(name=banner["name"], value=banner["name"])
        for banner in BANNERS
        if typed in banner["name"].lower()
    ][:25]


def banner_not_found_text(typed):
    if not BANNERS:
        return "There are no banners set up right now. An admin needs to check banners.py (the bot console says what is wrong)."
    typed = discord.utils.escape_mentions(discord.utils.escape_markdown(typed[:100]))
    names = ", ".join(f"**{banner['name']}**" for banner in BANNERS)
    return f"I couldn't find a banner called **{typed}**. The banners are: {names}"[:2000]


@bot.tree.command(name="roll")
@app_commands.describe(banner="Which banner to roll on (/banner shows them all)", amount="How many rolls to use (leave it empty to use all of them)")
@app_commands.autocomplete(banner=banner_autocomplete)
async def roll(interaction: discord.Interaction, banner: str, amount: int = None):
    """Pick a banner to roll on. Optionally specify amount to roll; otherwise roll all available."""
    chosen_banner = findBanner(BANNERS, banner)
    if not chosen_banner:
        await interaction.response.send_message(banner_not_found_text(banner), ephemeral=True)
        return

    user_data = inventory_collection.find_one({"user_id": interaction.user.id})
    if not user_data:
        await interaction.response.send_message("No inventory data found.")
        return

    rolls_available = user_data.get("rolls", 0)
    if rolls_available <= 0:
        await interaction.response.send_message(f"You do not have any rolls left for the **{chosen_banner['name']}** banner.")
        return

    # Determine how many rolls to perform
    if amount is None or amount <= 0:
        to_roll = rolls_available
    else:
        to_roll = min(amount, rolls_available)

    # Take the rolls first, but only if the user still has them
    # (stops 2 /roll commands at the same time from spending the same rolls twice)
    taken = inventory_collection.update_one(
        {"user_id": interaction.user.id, "rolls": {"$gte": to_roll}},
        {"$inc": {"rolls": -to_roll}},
    )
    if taken.modified_count == 0:
        await interaction.response.send_message("Your rolls changed while rolling, please try again.")
        return

    rolled_characters = [roll_character(chosen_banner) for _ in range(to_roll)]
    pity = apply_pity(user_data, chosen_banner, rolled_characters)
    update = {"$inc": {f"inventory.{char}": cnt for char, cnt in Counter(rolled_characters).items()}}
    if pity:
        update["$set"] = pity
    inventory_collection.update_one({"user_id": interaction.user.id}, update)

    embed = discord.Embed(title=f"{chosen_banner['name']} Rolls: x{to_roll}", color=chosen_banner["color"])
    if amount is not None and amount > rolls_available:
        embed.description = f"Requested {amount}, using {rolls_available} available."

    # Group results by rarity (highest first)
    for rarity in RARITY_ORDER:
        counts = Counter(char for char in rolled_characters if getRarity(char) == rarity)
        if counts:
            lines = [f"**{characterTitles.get(char, char)}** +{cnt}" for char, cnt in counts.items()]
            embed.add_field(name=f"{rarity} Characters:", value="\n".join(lines)[:1024], inline=False)

    # an SSSR pulled always shows its gif, otherwise the first SSR pulled does (the same gif its /char card uses)
    first_ssr = next((char for rarity in ("SSSR", "SSR") for char in rolled_characters if getRarity(char) == rarity), None)
    if first_ssr:
        embed.set_image(url=character_card(first_ssr).image.url)

    await interaction.response.send_message(embed=embed)

@bot.tree.command()
async def inventory(ctx):
    """Show Inventory"""
    # display inventory in some cool way maybe like how maki does and have buttons to flip through pages
    user_data = inventory_collection.find_one({"user_id": ctx.user.id})
    if user_data:
        rolls = user_data.get("rolls", 0)
        inventory = user_data.get("inventory", {})

      #  special_inventory = {char: count for char, count in inventory.items() if char in specialChar}
        sssr_inventory = {char: count for char, count in inventory.items() if char in secretChar}  # only shows once someone owns one
        ssr_inventory = {char: count for char, count in inventory.items() if char in ssrChar or char in specialChar}
        sr_inventory = {char: count for char, count in inventory.items() if char in srChar}
        r_inventory = {char: count for char, count in inventory.items() if char in rChar}

        embed = discord.Embed(title=f"{ctx.user.display_name}'s Inventory", color=0x3f48cc)

     #   if special_inventory:
      #      embed.add_field(name="Special Characters:", value="\n".join([f"{characterTitles[char]}: {count}" for char, count in special_inventory.items()]), inline=False)
        if sssr_inventory:
            embed.add_field(name="SSSR Characters:", value="\n".join([f"{characterTitles[char]}: {count}" for char, count in sssr_inventory.items()]), inline=False)
        if ssr_inventory:
            embed.add_field(name="SSR Characters:", value="\n".join([f"{characterTitles[char]}: {count}" for char, count in ssr_inventory.items()]), inline=False)

        if sr_inventory:
            embed.add_field(name="SR Characters:", value="\n".join([f"{characterTitles[char]}: {count}" for char, count in sr_inventory.items()]), inline=False)
        if r_inventory:
            embed.add_field(name="R Characters:", value="\n".join([f"{characterTitles[char]}: {count}" for char, count in r_inventory.items()]), inline=False)

        # skins bought in /shop premium, per card (the one that is on is marked), split over more fields if they don't fit in 1
        on = equipped_skins(user_data)
        lines = {}
        for skin in skinList:
            if skin_id(skin) in (user_data.get("skins") or []):
                lines.setdefault(skin["char"], []).append(skin["name"] + (" (on)" if on.get(skin["char"]) is skin else ""))
        field = ""
        for card, names in lines.items():
            line = f"{characterTitles.get(card, card)}: {', '.join(names)}"
            if field and len(field) + len(line) + 1 > 1024:
                embed.add_field(name="Skins:", value=field, inline=False)
                field = ""
            field += ("\n" if field else "") + line
        if field:
            embed.add_field(name="Skins:", value=field, inline=False)
        embed.add_field(name="Boondollars:", value=str(user_data.get("boondollars", 0)), inline=False)
        embed.add_field(name="Rolls:", value=str(rolls), inline=False)
        embed.add_field(name="Points Needed for Next Roll:", value=str(10 - user_data.get("counter", 0)), inline=False)

        await ctx.response.send_message(embed=embed)
    else:
        await ctx.response.send_message(f"{ctx.user.mention} No inventory data found.")

async def char_type_autocomplete(interaction: discord.Interaction, current: str):
    """The cards of the character (and rarity) already picked in /char or /recycle, so the user can pick 1 of them."""
    picked = interaction.namespace  # what the user filled in so far (character / rarity are None until they're picked)
    typed = current.strip().lower()
    return [
        app_commands.Choice(name=characterTitles[char], value=char)
        for char in character_groups.get(picked.character, all_characters)
        if (picked.rarity is None or getRarity(char) == picked.rarity) and typed in characterTitles[char].lower()
    ][:25]

# Ephemeral Message
@bot.tree.command()
@app_commands.rename(char_type="type")
@app_commands.describe(character="Which character to show", rarity="Only show this rarity (leave it empty to show every rarity)",
                       char_type="Only show this 1 card (leave it empty to show all of them)")
@app_commands.choices(character=character_group_choices, rarity=rarity_choices)
@app_commands.autocomplete(char_type=char_type_autocomplete)
async def char(interaction: discord.Interaction, character: app_commands.Choice[str], rarity: app_commands.Choice[str] = None, char_type: str = None):
    """Show Character Info"""
    # Every version of the character (only the chosen rarity if one was picked)
    char_dev_names = [char for char in character_groups[character.value] if rarity is None or getRarity(char) == rarity.value]
    if not char_dev_names:
        await interaction.response.send_message(f"**{character.name}** has no **{rarity.value}** characters!", ephemeral=True)
        return

    # Only the 1 card picked in type (the menu gives its dev name, typing the full title out works too)
    if char_type is not None:
        char_dev_names = [char for char in char_dev_names if char_type.strip().lower() in (char, characterTitles[char].lower())]
        if not char_dev_names:
            typed = discord.utils.escape_mentions(discord.utils.escape_markdown(char_type[:100]))
            rarity_text = f" **{rarity.value}**" if rarity else ""
            await interaction.response.send_message(f"**{typed}** is not one of **{character.name}'s**{rarity_text} cards! Pick one from the **type** menu.", ephemeral=True)
            return

    # anyone can look at any character, owning them isn't needed
    yesMax = "sssr_max" in char_dev_names
    if yesMax:
        await interaction.response.defer()
    else:
        await interaction.response.defer(ephemeral=True)

    embeds = [character_embed(char_dev_name) for char_dev_name in char_dev_names]

    # A message can hold 10 embeds and 6000 characters in total, so a big group gets split over more messages
    messages = [[]]
    for embed in embeds:
        if len(messages[-1]) == 10 or sum(len(e) for e in messages[-1]) + len(embed) > 6000:
            messages.append([])
        messages[-1].append(embed)

    # The messages below will be hidden from other users.
    for message_embeds in messages:
        await interaction.followup.send(embeds=message_embeds, ephemeral=not yesMax)
    if yesMax:
        await asyncio.sleep(2)  # asyncio.sleep instead of time.sleep so the whole bot doesn't freeze for 2 seconds
        await interaction.delete_original_response()


def character_embed(char_dev_name):
    """The /char card of 1 character."""
    if char_dev_name == "r_abraize":
        embed = r_abraizeEmbed()
    elif char_dev_name == "r_abraize2":
        embed = r_abraize2Embed()
    elif char_dev_name == "sr_abraize":
        embed = sr_abraizeEmbed()
    elif char_dev_name == "ssr_abraize":
        embed = ssr_abraizeEmbed()
    elif char_dev_name == "r_trey":
        embed = r_treyEmbed()
    elif char_dev_name == "sr_trey":
        embed = sr_treyEmbed()
    elif char_dev_name == "ssr_trey":
        embed = ssr_treyEmbed()
    elif char_dev_name == "r_noah":
        embed = r_noahEmbed()
    elif char_dev_name == "sr_noah":
        embed = sr_noahEmbed()
    elif char_dev_name == "r_freeman":
        embed = r_freemanEmbed()
    elif char_dev_name == "sr_freeman":
        embed = sr_freemanEmbed()
    elif char_dev_name == "ssr_jayden":
        embed = ssr_jaydenEmbed()
    elif char_dev_name == "r_stephen":
        embed = r_stephenEmbed()
    elif char_dev_name == "sr_stephen":
        embed = sr_stephenEmbed()
    elif char_dev_name == "sr_homestuck":
        embed = sr_homestuckEmbed()
    elif char_dev_name == "ssr_scottie":
        embed = ssr_scottieEmbed()
    elif char_dev_name == "r_homestuck":
        embed = r_homestuckEmbed()
    elif char_dev_name == "r_max":
        embed = r_maxEmbed()
    elif char_dev_name == "r_jaiden":
        embed = r_jaidenEmbed()
    elif char_dev_name == "ssr_casey":
        embed = ssr_caseyEmbed()
    elif char_dev_name == "ssr_steven":
        embed = ssr_stevenEmbed()
    elif char_dev_name == "ssr_hazi":
        embed = ssr_haziEmbed()
    elif char_dev_name == "ssr_sam":
        embed = ssr_samEmbed()
    elif char_dev_name == "ssr_aj":
        embed = ssr_ajEmbed()
    elif char_dev_name == "sr_binktop":
        embed = sr_binktopEmbed()
    elif char_dev_name == "r_freeman2":
        embed = r_freeman2Embed()
    elif char_dev_name == "sssr_max":
        embed = sssr_maxEmbed()
    else:
        embed = discord.Embed(title=characterTitles.get(char_dev_name, char_dev_name), description=f"Character **{char_dev_name}** does not have a card yet!", color=0x3f48cc)
    return embed


def bannerListEmbed():
    embed = discord.Embed(title="Banners", description="Use **/banner name:** to see what is inside a banner and **/roll** to roll on it.", color=0x3f48cc)
    if not BANNERS:
        embed.description = "There are no banners set up right now. An admin needs to check banners.py (the bot console says what is wrong)."
    for banner in BANNERS[:24]:
        embed.add_field(name=banner["name"], value=shortDescription(banner["description"]), inline=False)
    if len(BANNERS) > 24:
        embed.add_field(name=f"...and {len(BANNERS) - 24} more", value="Start typing in **/banner name:** to find them.", inline=False)
    return embed

def bannerEmbed(banner):
    embed = discord.Embed(title=banner["name"], description=banner["description"][:4096], color=banner["color"])
    if banner["image_url"]:
        embed.set_image(url=banner["image_url"])
    elif banner["image_file"]:
        embed.set_image(url=f"attachment://{banner['image_name']}")  # the file itself gets attached in banner_command
    # contents grouped by rarity, highest first (secret characters that are turned off were already left out when the banners loaded)
    for rarity in RARITY_ORDER:
        chars = banner["pools"][rarity]
        if not chars:
            continue
        rate = banner["rates"].get(rarity, 0)
        if rate:
            title = f"{rarity}: {rate:g}% ({rate / len(chars):.3g}% each)"
        else:
            title = f"{rarity}: 0% (can't be pulled)"
        lines = [("⭐ " if char in banner["featured"] else "") + characterTitles.get(char, char) for char in chars]
        embed.add_field(name=title, value="\n".join(lines)[:1024], inline=False)
    footer = f"Roll on this banner with /roll banner:{banner['name']}"
    if banner["featured"]:
        footer = "⭐ = featured • " + footer
    embed.set_footer(text=footer)
    return embed

@bot.tree.command(name="banner")
@app_commands.describe(name="Which banner to look at (leave it empty to list every banner)")
@app_commands.autocomplete(name=banner_autocomplete)
async def banner_command(interaction: discord.Interaction, name: str = None):
    """Show the banners and what can be pulled from them"""
    # every /banner reply is ephemeral: only the person who used the command sees it, and Discord gives it a "Dismiss message" link
    if name is None:
        await interaction.response.send_message(embed=bannerListEmbed(), ephemeral=True)
        return

    chosen_banner = findBanner(BANNERS, name)
    if not chosen_banner:
        await interaction.response.send_message(banner_not_found_text(name), ephemeral=True)
        return

    embed = bannerEmbed(chosen_banner)
    # pictures from the graphics folder have to be attached to the message, web links don't
    if chosen_banner["image_file"] and os.path.exists(chosen_banner["image_file"]):
        await interaction.response.send_message(embed=embed, file=discord.File(chosen_banner["image_file"], filename=chosen_banner["image_name"]), ephemeral=True)
    else:
        if chosen_banner["image_file"]:
            embed.set_image(url=None)  # the picture was deleted after the bot started
        await interaction.response.send_message(embed=embed, ephemeral=True)


# ============================================================================
# ITEMS: /shop item, /item equip and /item show
# ============================================================================
# Players buy items with Grist and put 1 of them in their team's item slot, the item helps the whole team in battle
# Saved on the player: "grist" (a number), "items" (names of the items they own, 1 of each), "equipped_item" (a name or None)
# Players from before items existed don't have those fields yet, a missing field counts as 0 / nothing
# Every /item reply is ephemeral: only the person who used the command sees it

item_group = app_commands.Group(name="item", description="Equip and look at items")
shop_group = app_commands.Group(name="shop", description="Buy items with Grist (item) and skins with Boondollars (premium)")


def itemStoreEmbed(user_data):
    owned = ownedItems(user_data)
    rolls = user_data.get("rolls", 0)
    embed = discord.Embed(title="Item Store", description=f"You have **{user_data.get('grist', 0)}** Grist and **{rolls}** roll{'' if rolls == 1 else 's'}.\nPress a button to buy something. Put items on your team with **/item equip**.", color=0x3f48cc)
    if not STORE_ITEMS:
        embed.description += "\nThere are no items for sale right now. An admin needs to check the items collection in MongoDB (the bot console says what is wrong)."
    # rolls can be bought as many times as they like (the price is rollPrice in utils.py)
    embed.add_field(name=f"🎲 Roll • {rollPrice} Grist", value="One roll to use on any banner with **/roll**. You can buy as many as you like.", inline=False)
    embed.add_field(name=f"🎲 {rollBundleAmount} Rolls • {rollBundlePrice} Grist", value=f"{rollBundleAmount} rolls at once for less Grist. You can buy as many as you like.", inline=False)
    for item in STORE_ITEMS[:MAX_STORE_ITEMS]:
        if item["name"] == user_data.get("equipped_item"):
            status = " ⭐ Equipped"
        elif item["name"] in owned:
            status = " ✅ Owned"
        else:
            status = ""
        name = f"{itemTitle(item)} • {item['price']} Grist{status}"[:256]
        value = f"{item['description']}\n**Effect:** {item['effect_text']}"[:1024]
        if len(embed) + len(name) + len(value) > 5800:  # an embed can only hold 6000 characters in total
            embed.add_field(name="...", value="Not every item fits here, but they can all still be bought with the buttons.", inline=False)
            break
        embed.add_field(name=name, value=value, inline=False)
    if os.path.exists(SHOP_IMAGE):
        embed.set_image(url="attachment://shop.png")  # the picture itself gets attached in /shop item
    return embed


def itemMessage(item, heading, description):
    """The embed for 1 item, plus its picture attached when it is a file in the bot folder (ready for send_message)."""
    embed = discord.Embed(title=heading[:256], description=description[:4096], color=0x3f48cc)
    embed.add_field(name="Effect:", value=item["effect_text"][:1024], inline=False)
    message = {"embed": embed, "ephemeral": True}
    if item["image_url"]:
        embed.set_thumbnail(url=item["image_url"])
    elif item["image_file"] and os.path.exists(item["image_file"]):
        embed.set_thumbnail(url=f"attachment://{item['image_name']}")
        message["file"] = discord.File(item["image_file"], filename=item["image_name"])
    return message


class ItemStoreView(discord.ui.View):
    """A Buy a Roll button, then 1 buy button per item in the store (items the player already owns are greyed out)."""

    def __init__(self, user_data):
        super().__init__(timeout=180)
        self.store_interaction = None  # the /shop item interaction, used to grey out the buttons when they time out
        self.show_buttons(user_data)

    def show_buttons(self, user_data):
        self.clear_items()
        roll_button = discord.ui.Button(label=f"🎲 Buy a Roll ({rollPrice} Grist)", style=discord.ButtonStyle.primary, row=0)
        roll_button.callback = self.buy_roll
        self.add_item(roll_button)
        bundle_button = discord.ui.Button(label=f"🎲 Buy {rollBundleAmount} Rolls ({rollBundlePrice} Grist)", style=discord.ButtonStyle.primary, row=0)
        bundle_button.callback = lambda interaction: self.buy_roll(interaction, rollBundleAmount, rollBundlePrice)
        self.add_item(bundle_button)
        owned = ownedItems(user_data)
        for index, item in enumerate(STORE_ITEMS[:MAX_STORE_ITEMS], start=2):  # start=2 because the 2 roll buttons are first
            emoji = f"{item['emoji']} " if item["emoji"] else ""
            if item["name"] in owned:
                button = discord.ui.Button(label=f"{emoji}{item['name']} (owned)"[:80], style=discord.ButtonStyle.secondary, disabled=True, row=index // 5)
            else:
                button = discord.ui.Button(label=f"{emoji}{item['name']} ({item['price']} Grist)"[:80], style=discord.ButtonStyle.success, row=index // 5)
                button.callback = self.buy_pressed(item["name"])
            self.add_item(button)

    def buy_pressed(self, item_name):
        async def callback(interaction: discord.Interaction):
            item = findItem(STORE_ITEMS, item_name)
            # take the Grist and give the item in 1 update, and only if they can afford it and don't own it yet
            # (so double clicking can't buy it twice or take the Grist below 0)
            bought = inventory_collection.update_one(
                {"user_id": interaction.user.id, "grist": {"$gte": item["price"]}, "items": {"$ne": item["name"]}},
                {"$inc": {"grist": -item["price"]}, "$push": {"items": item["name"]}},
            )
            user_data = inventory_collection.find_one({"user_id": interaction.user.id})
            if not user_data:
                await interaction.response.send_message(f"{interaction.user.mention} No inventory data found. Please contact an Admin immediately.", ephemeral=True)
                return
            if bought.modified_count == 0:
                if item["name"] in ownedItems(user_data):
                    text = f"You already own **{itemTitle(item)}**. Put it on your team with **/item equip**."
                else:
                    grist = user_data.get("grist", 0)
                    text = f"You need **{item['price'] - grist}** more Grist to buy **{itemTitle(item)}**. It costs **{item['price']}** and you have **{grist}**."
                await interaction.response.send_message(text, ephemeral=True)
                return
            # show the new Grist and grey the item out in the store, then confirm the purchase
            self.show_buttons(user_data)
            await interaction.response.edit_message(embed=itemStoreEmbed(user_data), view=self)
            await interaction.followup.send(f"You bought **{itemTitle(item)}** for **{item['price']}** Grist! You have **{user_data.get('grist', 0)}** Grist left.\nPut it on your team with **/item equip**.", ephemeral=True)
        return callback

    async def buy_roll(self, interaction: discord.Interaction, amount=1, price=rollPrice):
        # take the Grist and give the roll(s) in 1 update, and only if they can afford it (so the Grist can't go below 0)
        bought = inventory_collection.update_one(
            {"user_id": interaction.user.id, "grist": {"$gte": price}},
            {"$inc": {"grist": -price, "rolls": amount}},
        )
        what = "a roll" if amount == 1 else f"{amount} rolls"
        user_data = inventory_collection.find_one({"user_id": interaction.user.id})
        if not user_data:
            await interaction.response.send_message(f"{interaction.user.mention} No inventory data found. Please contact an Admin immediately.", ephemeral=True)
            return
        if bought.modified_count == 0:
            grist = user_data.get("grist", 0)
            await interaction.response.send_message(f"You need **{price - grist}** more Grist to buy {what}. It costs **{price}** and you have **{grist}**.", ephemeral=True)
            return
        # show the new Grist and rolls in the store, then confirm the purchase
        self.show_buttons(user_data)
        await interaction.response.edit_message(embed=itemStoreEmbed(user_data), view=self)
        rolls = user_data.get("rolls", 0)
        await interaction.followup.send(f"You bought {what} for **{price}** Grist! You have **{rolls}** roll{'' if rolls == 1 else 's'} and **{user_data.get('grist', 0)}** Grist left.\nUse it with **/roll**.", ephemeral=True)

    async def on_timeout(self):
        # grey out the buttons once the store has been open for 3 minutes
        for child in self.children:
            child.disabled = True
        if self.store_interaction:
            try:
                await self.store_interaction.edit_original_response(view=self)
            except discord.HTTPException:
                pass


@shop_group.command(name="item")
async def item_store(interaction: discord.Interaction):
    """Buy items with Grist"""
    user_data = inventory_collection.find_one({"user_id": interaction.user.id})
    if not user_data:
        await interaction.response.send_message(f"{interaction.user.mention} No inventory data found. Please contact an Admin immediately.", ephemeral=True)
        return
    view = ItemStoreView(user_data)
    message = {"embed": itemStoreEmbed(user_data), "view": view, "ephemeral": True}
    if os.path.exists(SHOP_IMAGE):
        message["file"] = discord.File(SHOP_IMAGE, filename="shop.png")
    await interaction.response.send_message(**message)
    view.store_interaction = interaction


# Suggestions while typing in /item equip: only the items the player owns, plus Nothing to empty the slot
async def owned_item_autocomplete(interaction: discord.Interaction, current: str):
    user_data = inventory_collection.find_one({"user_id": interaction.user.id}) or {}
    typed = current.strip().lower()
    equipped = user_data.get("equipped_item")
    choices = []
    for name in ownedItems(user_data):
        item = findItem(ITEMS, name)
        if item and typed in item["name"].lower():
            label = itemTitle(item) + (" (equipped)" if item["name"] == equipped else "")
            choices.append(app_commands.Choice(name=label[:100], value=item["name"]))
    if equipped and typed in "nothing (unequip your item)":
        choices.append(app_commands.Choice(name="Nothing (unequip your item)", value="unequip"))
    return choices[:25]


@item_group.command(name="equip")
@app_commands.describe(item="The item to put in your team's item slot (pick Nothing to empty the slot)")
@app_commands.autocomplete(item=owned_item_autocomplete)
async def item_equip(interaction: discord.Interaction, item: str):
    """Put one of your items in your team's item slot"""
    user_data = inventory_collection.find_one({"user_id": interaction.user.id})
    if not user_data:
        await interaction.response.send_message(f"{interaction.user.mention} No inventory data found. Please contact an Admin immediately.", ephemeral=True)
        return
    equipped = user_data.get("equipped_item")
    old_item = findItem(ITEMS, equipped)
    old_title = itemTitle(old_item) if old_item else equipped

    # Nothing empties the item slot, the item stays with their items
    if isUnequip(item):
        if not equipped:
            await interaction.response.send_message("You don't have an item equipped.", ephemeral=True)
            return
        inventory_collection.update_one({"user_id": interaction.user.id}, {"$set": {"equipped_item": None}})
        await interaction.response.send_message(f"Took **{old_title}** off your team. It's back with your items and your item slot is empty.", ephemeral=True)
        return

    chosen = findItem(ITEMS, item)
    owned = ownedItems(user_data)
    if not chosen:
        typed = discord.utils.escape_mentions(discord.utils.escape_markdown(item[:100]))
        yours = ", ".join(f"**{itemTitle(findItem(ITEMS, name))}**" for name in owned if findItem(ITEMS, name))
        text = f"There's no item called **{typed}**. " + (f"Your items are: {yours}" if yours else "You don't own any items yet, buy one with **/shop item**.")
        await interaction.response.send_message(text[:2000], ephemeral=True)
        return
    if chosen["name"] not in owned:
        if chosen["effect"] == "grist_chest":
            how = f"It opens as soon as it drops from **{chosen['drop_from']}**, so it can't be kept or equipped."
        elif chosen["in_store"]:
            how = "Buy it with **/shop item** first."
        elif chosen["drop_from"]:
            how = f"It can only be found by beating **{chosen['drop_from']}** in /battle."
        elif any(achievement["reward"].get("item") == chosen["name"] for achievement in achievementList):
            name = next(achievement["name"] for achievement in achievementList if achievement["reward"].get("item") == chosen["name"])
            how = f"It's the reward for the **{name}** achievement (see /achievements)."
        else:
            how = "It can't be bought."
        await interaction.response.send_message(f"You don't own **{itemTitle(chosen)}** yet. {how}", ephemeral=True)
        return
    if not user_data.get("team"):
        # same message as /viewteam when there is no team
        embed = discord.Embed(title="No Team Set", description="You have not set a team yet. Use the /team command to set your team of 4 characters.", color=0x3f48cc)
        await interaction.response.send_message(embed=embed, ephemeral=True)
        return
    if equipped == chosen["name"]:
        await interaction.response.send_message(f"**{itemTitle(chosen)}** is already equipped.", ephemeral=True)
        return

    # only equip it if they still own it
    inventory_collection.update_one({"user_id": interaction.user.id, "items": chosen["name"]}, {"$set": {"equipped_item": chosen["name"]}})
    notes = ["Your whole team gets this bonus in battle."]
    if equipped:
        notes.append(f"**{old_title}** went back to your items.")
    if user_data.get("inBattle"):
        notes.append("It starts working in your next battle.")
    await interaction.response.send_message(**itemMessage(chosen, f"Equipped {itemTitle(chosen)}", "\n".join(notes)))


@item_group.command(name="show")
async def item_show(interaction: discord.Interaction):
    """Show the item in your team's item slot"""
    user_data = inventory_collection.find_one({"user_id": interaction.user.id})
    if not user_data:
        await interaction.response.send_message(f"{interaction.user.mention} No inventory data found. Please contact an Admin immediately.", ephemeral=True)
        return
    equipped = user_data.get("equipped_item")
    item = findItem(ITEMS, equipped)
    if not equipped:
        await interaction.response.send_message("You don't have an item equipped. Buy one with **/shop item**, then put it on your team with **/item equip**.", ephemeral=True)
    elif not item:
        name = discord.utils.escape_mentions(discord.utils.escape_markdown(str(equipped)[:100]))
        await interaction.response.send_message(f"Your equipped item **{name}** isn't in the game anymore, so it does nothing. Pick another one with **/item equip**.", ephemeral=True)
    else:
        await interaction.response.send_message(**itemMessage(item, f"Equipped Item: {itemTitle(item)}", item["description"]))


bot.tree.add_command(item_group)


# ============================================================================
# DAILY REWARDS: /daily
# ============================================================================
# The rewards are in daily_rewards.py, daily_helper.py works out the streak and the reward
# Saved on the player: "last_daily" (when they last claimed, a UTC date), "daily_streak" (the day 1-7 they last claimed)
# and "daily_got_sr_noah" (true once /daily gave them Noah Cave, it stays true even if they recycle him)
# Players without those fields have never claimed and can claim straight away. Every /daily reply is ephemeral

def character_card(char):
    """The /char embed of a character (each one has a function above called <character>Embed, like sr_noahEmbed)."""
    make_card = globals().get(f"{char}Embed")
    return make_card() if make_card else discord.Embed(title=characterTitles.get(char, char), color=0x3f48cc)


def add_daily_fields(embed, user_data, now, streak):
    """The streak bar and what the next claim gives (and when)."""
    embed.add_field(name="Streak:", value=f"Day {streak}/{daily_helper.STREAK_DAYS}\n{daily_helper.streakBar(streak)}", inline=False)
    day, reward_text, ready_at, streak_ends = daily_helper.nextClaim(user_data, now)
    when = f"Claim it {daily_helper.discordTime(ready_at)}"
    if day > 1:
        when += f", before {daily_helper.discordTime(streak_ends, 'f')} to keep your streak"
    embed.add_field(name="Next reward:", value=f"Day {day}: {reward_text}\n{when}.", inline=False)


@bot.tree.command(name="daily")
async def daily_command(interaction: discord.Interaction):
    """Claim your daily reward (a 7 day streak)"""
    if not daily_helper.dailyRewardsReady():
        await interaction.response.send_message("Daily rewards aren't set up right now. An admin needs to check daily_rewards.py (the bot console says what is wrong).", ephemeral=True)
        return
    user_data = inventory_collection.find_one({"user_id": interaction.user.id})
    if not user_data:
        await interaction.response.send_message(f"{interaction.user.mention} No inventory data found. Please contact an Admin immediately.", ephemeral=True)
        return

    now = daily_helper.utcNow()
    plan = daily_helper.planClaim(user_data, now)
    if plan["ready"]:
        # the 24 hour check, the new streak and the reward all happen in 1 update, and only if nothing changed since the
        # player was read above (so 2 /daily at the same moment can only give the reward once)
        claimed = inventory_collection.update_one(daily_helper.claimFilter(interaction.user.id, user_data, plan, now), daily_helper.claimUpdate(plan, now))
        user_data = inventory_collection.find_one({"user_id": interaction.user.id}) or user_data
        if claimed.modified_count == 0:
            plan = daily_helper.planClaim(user_data, now)  # usually another /daily got there first, so now it's too early
            if plan["ready"]:
                await interaction.response.send_message("Your daily reward changed while claiming, please try **/daily** again.", ephemeral=True)
                return

    # too early: nothing in the database changed
    if not plan["ready"]:
        embed = discord.Embed(title="⏳ Too early!", description=f"You already claimed your daily reward. Come back in **{daily_helper.timeLeft(plan['readyAt'], now)}** ({daily_helper.discordTime(plan['readyAt'])}).", color=0x3f48cc)
        add_daily_fields(embed, user_data, now, plan["streak"])
        await interaction.response.send_message(embed=embed, ephemeral=True)
        return

    reward = plan["reward"]
    notes = []
    if plan["broken"]:
        notes.append(f"More than {daily_helper.settings['grace']:g} hours passed since your last claim, so your streak was reset to Day 1.")
    if reward["insteadOf"]:
        notes.append(f"You already own (or already got) **{characterTitles.get(reward['insteadOf'], reward['insteadOf'])}**, so you got rolls instead.")
    if reward["character"]:
        # the special announcement: the character's /char card (with its gif) as the reward message
        title = characterTitles.get(reward["character"], reward["character"])
        embed = character_card(reward["character"])
        embed.title = f"🎉 Day {plan['day']} Reward: {title}!"
        embed.description = "\n".join([f"You got {daily_helper.describeReward(reward)}!",
                                       f"**{title}** is now in your inventory. Look at them with **/char** and put them on your team with **/team**."] + notes)
    else:
        embed = discord.Embed(title=f"📅 Daily Reward: Day {plan['day']}/{daily_helper.STREAK_DAYS}", description="\n".join([f"You got {daily_helper.describeReward(reward)}!"] + notes), color=0x3f48cc)
    embed.add_field(name="Grist:", value=str(user_data.get("grist", 0)), inline=True)
    if reward["rolls"]:
        embed.add_field(name="Rolls:", value=str(user_data.get("rolls", 0)), inline=True)
    add_daily_fields(embed, user_data, now, plan["day"])
    await interaction.response.send_message(embed=embed, ephemeral=True)


class View(discord.ui.View):
    @discord.ui.button(label="Yes", style=discord.ButtonStyle.green, custom_id="yes_button", emoji="♻️")
    async def yes_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer()

    @discord.ui.button(label="No", style=discord.ButtonStyle.red, custom_id="no_button", emoji="🥺")
    async def no_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer()

class PickView(discord.ui.View):
    """A menu to pick 1 character from (/recycle uses it when more than 1 of the user's characters match)."""
    def __init__(self, options):
        super().__init__()
        self.pick_menu.options = options

    @discord.ui.select(placeholder="Pick which one to recycle", custom_id="pick_menu")
    async def pick_menu(self, interaction: discord.Interaction, select: discord.ui.Select):
        await interaction.response.defer()

#Recycle Command
@bot.tree.command()
@app_commands.rename(char_type="type")
@app_commands.describe(character="Which character to recycle", rarity="Only this rarity (leave it empty to pick from every rarity)", amount="How many to recycle",
                       char_type="The 1 card to recycle (leave it empty to pick from a menu if more than 1 match)")
@app_commands.choices(character=character_group_choices, rarity=rarity_choices)
@app_commands.autocomplete(char_type=char_type_autocomplete)
async def recycle(ctx: discord.Interaction, character: app_commands.Choice[str], amount: int, rarity: app_commands.Choice[str] = None, char_type: str = None):
    # SSR = 100 points to counter, SR = 5 points to counter, R = 1 point to counter
    # 10 r's for 1 roll, 2 sr for 2 rolls and 1 ssr for 10 rolls
    # if counter = 10 inside mongodb per user then give 1 roll otherwise update and tell user to recycle more
    """Recycle Characters for Rolls"""
    # Example: /recycle abraize 10 R
    # then show embed saying "Would you like to recycle" [character] x [amount], "you will gain [calculated rolls] rolls" (calculated rolls may be in decimal format for example if they recycle 15 r's then it will say 1.5 rolls)

    # a 0 or negative amount used to give the user free characters instead of taking them away
    if amount < 1:
        await ctx.response.send_message("You have to recycle at least **1** character.", ephemeral=True)
        return

    # Every version of the character (only the chosen rarity if one was picked), same as /char
    char_dev_names = [char for char in character_groups[character.value] if rarity is None or getRarity(char) == rarity.value]
    if not char_dev_names:
        await ctx.response.send_message(f"**{character.name}** has no **{rarity.value}** characters!", ephemeral=True)
        return

    # Only the 1 card picked in type (the menu gives its dev name, typing the full title out works too), same as /char
    if char_type is not None:
        char_dev_names = [char for char in char_dev_names if char_type.strip().lower() in (char, characterTitles[char].lower())]
        if not char_dev_names:
            typed = discord.utils.escape_mentions(discord.utils.escape_markdown(char_type[:100]))
            rarity_text = f" **{rarity.value}**" if rarity else ""
            await ctx.response.send_message(f"**{typed}** is not one of **{character.name}'s**{rarity_text} cards! Pick one from the **type** menu.", ephemeral=True)
            return

    async def send(**message):
        """The first message answers the command, after the pick menu it replaces the menu instead."""
        if ctx.response.is_done():
            await ctx.edit_original_response(content=message.get("content"), embed=message.get("embed"), view=message.get("view"))
        else:
            await ctx.response.send_message(**message, ephemeral=True)

    user_data = inventory_collection.find_one({"user_id": ctx.user.id})
    if user_data:
        inventory = user_data.get("inventory", {})
        owned = [char for char in char_dev_names if inventory.get(char, 0) >= 1]

        # Check if user owns the character
        if not owned:
            if "sssr_max" in char_dev_names:
                embed = discord.Embed(title="You Can't Recycle What You Don't Know", color=0x000000)
                await ctx.response.send_message(embed=embed, ephemeral=True)
                await asyncio.sleep(2)
                await ctx.delete_original_response()
                return
            await ctx.response.defer(ephemeral=True)
            await ctx.followup.send(file=discord.File(otherImages["no_own_png"]), ephemeral=True)
            return

        # More than 1 match (like Abraize's 2 R's) and no type was picked, so the user picks which one from a menu
        char_dev_name = owned[0]
        if len(owned) > 1:
            options = [discord.SelectOption(label=characterTitles.get(char, char)[:100], value=char, description=f"{getRarity(char)}, you have x{inventory[char]}")
                       for char in owned[:25]]
            await ctx.response.send_message(f"Which **{character.name}** do you want to recycle **x{amount}** of?", view=PickView(options), ephemeral=True)
            menu = await ctx.original_response()

            def picked(interaction: discord.Interaction):
                return (interaction.user.id == ctx.user.id
                        and interaction.message is not None and interaction.message.id == menu.id
                        and (interaction.data or {}).get("custom_id") == "pick_menu")
            try:
                pick = await bot.wait_for("interaction", check=picked, timeout=30.0)
            except asyncio.TimeoutError:
                await send(content="Recycling timed out. Please try again.")
                return
            char_dev_name = pick.data["values"][0]

        char_title = characterTitles.get(char_dev_name, char_dev_name)
        char_count = inventory.get(char_dev_name, 0)

        if char_count >= amount:
            # Determine points based on character rarity (specialChar characters are SSR too)
            if char_dev_name in ssrChar or char_dev_name in specialChar:
                points = 100 * amount
            elif char_dev_name in srChar:
                points = 5 * amount
            elif char_dev_name in rChar:
                points = 1 * amount
            else:
                await send(content=f"Character **{char_title}** does not exist!")
                return

            # SSRs give Boondollars too (ssrRecycleBoondollars in utils.py), on top of their rolls
            boondollars = ssrRecycleBoondollars * amount if (char_dev_name in ssrChar or char_dev_name in specialChar) else 0

            # Calculate rolls to add
            # rolls to add must be integer never float
            current_points = user_data.get("counter", 0)
            total_points = current_points + points
            rolls_to_add = total_points // 10  # 10 points = 1 roll

            # embed awaiting user confirmation by button click yes or no to recycle or not
            embed = discord.Embed(title=f"Would you like to recycle {char_title} x {amount}? ", color=0x3f48cc)
            if boondollars:
                embed.description = f"You'll also get **{boondollars}** Boondollars."
            await send(embed=embed, view=View())
            prompt = await ctx.original_response()

            # if view is custom id of yes button then proceed with recycling
            # (only buttons on THIS message count, and other interactions like slash commands don't have a custom_id at all)
            def check(interaction: discord.Interaction):
                return (interaction.user.id == ctx.user.id
                        and interaction.message is not None and interaction.message.id == prompt.id
                        and (interaction.data or {}).get("custom_id") in ["yes_button", "no_button"])
            try:
                interaction = await bot.wait_for("interaction", check=check, timeout=10.0)

                if interaction.data["custom_id"] == "yes_button":
                    # Proceed with recycling
                    # Counter examples: if points = 20 then add 2 rolls and counter = 0, if points = 15 then add 1 roll and counter = 5, if points = 7 then add 0 rolls and counter = 7
                    # if points = 5 and they recycled 1 sr which is 5 points then add 1 roll and set coutner to 0
                    # Remove full tens from the counter and convert them into rolls
                    # (counter is read again because it could have changed while the buttons were up)
                    current_points = (inventory_collection.find_one({"user_id": ctx.user.id}) or {}).get("counter", 0)
                    new_total = current_points + points
                    rolls_gain = new_total // 10
                    new_counter = new_total % 10

                    # only recycle if they still have enough (stops 2 recycle prompts from recycling the same characters twice)
                    recycled = inventory_collection.update_one(
                        {"user_id": ctx.user.id, f"inventory.{char_dev_name}": {"$gte": amount}},
                        {
                            "$inc": {
                                f"inventory.{char_dev_name}": -amount,
                                "rolls": rolls_gain,
                                **({"boondollars": boondollars} if boondollars else {})
                            },
                            "$set": {
                                "counter": new_counter
                            }
                        }
                    )
                    if recycled.modified_count == 0:
                        await ctx.followup.send(f"You no longer have enough **{char_title}'s** to recycle **x{amount}**.", ephemeral=True)
                        await ctx.edit_original_response(view=None)
                        return

                    # if character count goes to 0 then remove character from inventory (and from their team so they can't battle with it)
                    updated_user_data = inventory_collection.find_one({"user_id": ctx.user.id})
                    updated_inventory = updated_user_data.get("inventory", {})
                    if updated_inventory.get(char_dev_name, 0) == 0:
                        inventory_collection.update_one(
                            {"user_id": ctx.user.id},
                            {"$unset": {f"inventory.{char_dev_name}": ""}, "$pull": {"team": char_dev_name}}
                        )
                   # user_data = inventory_collection.find_one({"user_id": ctx.user.id})


                  #  if rolls_to_add == 0:
                    embed = discord.Embed(title=f"Recycled **{char_title} x{amount}**. Your total rolls is **{updated_user_data.get('rolls', 0)}** rolls.", color=0x3f48cc)
                    if boondollars:
                        embed.description = f"💎 +**{boondollars}** Boondollars (you have **{updated_user_data.get('boondollars', 0)}** now)"
                    embed.set_image(url=otherImages["recycle_gif"])
                    await ctx.followup.send(embed=embed, ephemeral=True)
                else:  # no_button pressed
                    await ctx.followup.send("Recycling cancelled.", ephemeral=True)
            except asyncio.TimeoutError:
                await ctx.followup.send("Recycling timed out. Please try again.", ephemeral=True)
            # take the Yes / No buttons away once they've been answered or timed out
            await ctx.edit_original_response(view=None)


        else:
            await send(content=f"You do not have enough **{char_title}'s** to recycle **x{amount}**. You currently have **x{char_count}**.")
    else:
        await ctx.response.send_message(f"{ctx.user.mention} No inventory data found. Please contact an Admin immediately.", ephemeral=True)

@bot.tree.command()
async def viewteam(ctx: discord.Interaction):
    """View your Team of maximum 4 Characters"""
    user_data = inventory_collection.find_one({"user_id": ctx.user.id})
    if user_data:
        team = user_data.get("team", [])
        if team:
            embed = discord.Embed(title=f"{ctx.user.display_name}'s Team", color=0x3f48cc)
            team_titles = [characterTitles.get(char, char) for char in team]
            for i, title in enumerate(team_titles, 1):
                embed.add_field(name=f"Slot {i}", value=title, inline=False)
            # the team's item slot (/item equip)
            equipped = findItem(ITEMS, user_data.get("equipped_item"))
            embed.add_field(name="Item", value=itemTitle(equipped) if equipped else "Empty (use /item equip)", inline=False)
            await ctx.response.send_message(embed=embed)
        else:
            embed = discord.Embed(title="No Team Set", description="You have not set a team yet. Use the /team command to set your team of 4 characters.", color=0x3f48cc)
            await ctx.response.send_message(embed=embed)
    else:
        embed = discord.Embed(title="Error", description=f"{ctx.user.mention} No inventory data found.", color=0xff0000)
        await ctx.response.send_message(embed=embed)

# there cannot be 2 of the same character for example /team r_abraize r_abraize r_noah r_freeman is invalid and /team r_abraize sr_abraize r_noah r_freeman is invalid
TEAM_CHAR_CHOICES = character_group_choices + [app_commands.Choice(name="None", value="none")]  # None = that slot stays empty


def card_autocomplete(char_option):
    """type menus (/team type1-type4, /profile edit favorite_type): every card of the character picked in char_option, no rarity
    (every card until a character is picked)."""
    async def autocomplete(interaction: discord.Interaction, current: str):
        typed = current.strip().lower()
        picked = getattr(interaction.namespace, char_option, None)
        if picked == "none":
            return [app_commands.Choice(name="None", value="none")]  # an empty /team slot has no cards
        cards = character_groups.get(picked, all_characters)
        return [app_commands.Choice(name=characterTitles[char], value=char) for char in cards if typed in characterTitles[char].lower()][:25]
    return autocomplete


@bot.tree.command()
@app_commands.describe(**{f"char{n}": f"Team slot {n}: which character (None leaves the slot empty)" for n in range(1, 5)},
                       **{f"type{n}": f"Slot {n}: which of their cards (None if the slot is None)" for n in range(1, 5)})
@app_commands.choices(char1=TEAM_CHAR_CHOICES, char2=TEAM_CHAR_CHOICES, char3=TEAM_CHAR_CHOICES, char4=TEAM_CHAR_CHOICES)
@app_commands.autocomplete(type1=card_autocomplete("char1"), type2=card_autocomplete("char2"), type3=card_autocomplete("char3"), type4=card_autocomplete("char4"))
async def team(ctx: discord.Interaction, char1: app_commands.Choice[str], type1: str, char2: app_commands.Choice[str], type2: str,
               char3: app_commands.Choice[str], type3: str, char4: app_commands.Choice[str], type4: str):
    """Set your Team of up to 4 Characters"""
    user_data = inventory_collection.find_one({"user_id": ctx.user.id})
    if not user_data:
        # before this it said "Team Updated Successfully!" even though nothing was saved
        await ctx.response.send_message(f"{ctx.user.mention} No inventory data found. Please contact an Admin immediately.")
        return
    inventory = user_data.get("inventory", {})

    # every slot (all required, in order): the character picked in char (like /char) and their card picked in type
    # (the menu gives its dev name, typing the full title out works too). A None slot stays empty, the ones after it move up
    team_chars = []
    for slot, (picked, typed) in enumerate(((char1, type1), (char2, type2), (char3, type3), (char4, type4)), start=1):
        if picked.value == "none":
            continue
        char = next((card for card in character_groups[picked.value] if typed.strip().lower() in (card, characterTitles[card].lower())), None)
        if not char:
            shown = discord.utils.escape_mentions(discord.utils.escape_markdown(typed.strip()[:100]))
            await ctx.response.send_message(f"**{shown}** is not one of **{picked.name}'s** cards! Pick one from the **type{slot}** menu.", ephemeral=True)
            return
        team_chars.append(char)
    if not team_chars:
        await ctx.response.send_message("Your team needs at least 1 character, they can't all be **None**!", ephemeral=True)
        return
    team_titles = [characterTitles[char] for char in team_chars]

    # Check for duplicates
    if len(team_chars) != len(set(team_chars)):
        await ctx.response.send_message("You cannot have duplicate characters in your team!")
        return

    # cannot have 2 versions of the same character for example r_abraize and ssr_abraize
    base_names = set()
    for char in team_chars:
        parts = char.split('_', 1)
        base_name = parts[1] if len(parts) > 1 else char
        base_name = base_name.rstrip("0123456789")  # r_abraize2 is still Abraize
        if base_name in base_names:
            await ctx.response.send_message(f"You cannot have multiple versions of the same character in your team! **({base_name})**")
            return
        base_names.add(base_name)

    # Check if user owns the characters
    for char in team_chars:
        if inventory.get(char, 0) < 1:
            if char == "sssr_max":
                embed = discord.Embed(title="Is It On Your Team?", color=0x000000)
                await ctx.response.send_message(embed=embed)
                await asyncio.sleep(2)
                await ctx.delete_original_response()
                return
            await ctx.response.defer()
            await ctx.followup.send(file=discord.File(otherImages["no_own_png"]))
            return

    # Update team in database
    inventory_collection.update_one(
        {"user_id": ctx.user.id},
        {"$set": {"team": team_chars}}
    )

    # show titles of characters in team
    await ctx.response.send_message("Team Updated Successfully! Your team order is:\n" + "\n".join(team_titles))

# ============================================================================
# CHARACTER ABILITIES MAPPING
# ============================================================================
# Maps character names to their abilities (skills 1, 2, 3, and optional ultimate)
# Format: character_name: [skill1, skill2, skill3] or [skill1, skill2, skill3, ultimate]

# Battle Command - PvE
# The battle screen has 8 total slots, 4 for the player's team and 4 for the enemy team (enemy team does not have to fill all 4 slots)
# There are multiple enemy types to fight
# Currently: Ruffian, Grunt, Spearman, Agent
# There will be multiple backgrounds to choose from but currently will be randomly decided
# Using Pillow (PIL) we will create a battle screen image that shows the player's team on the right and the enemy team on the left with background

# ============================================================================
# DYNAMIC CHARACTER POSITIONING SYSTEM
# ============================================================================
#
# This system ensures characters are properly placed on the battle screen
# based on their "feet" position, preventing cutoff issues.
#
# HOW TO ADD A NEW CHARACTER:
# 1. Add the character's PNG file to the repository
# 2. Add an entry to characterImages dictionary (already done for most)
# 3. Calculate the character's feet position:
#    - Open the character image
#    - Find the width and height (e.g., using PIL: Image.open("char.png").size)
#    - Default feet position is (width/2, height) - bottom-middle of image
#    - Add entry to characterFeet dictionary below
# 4. If the character floats, add an entry to characterFloatingOffset
#    - Use negative values to move up (floating)
#    - Use positive values to move down
#
# HOW TO FINE-TUNE CHARACTER POSITIONING:
# 1. Run the battle command and examine the output
# 2. If a character's feet don't align properly:
#    - Adjust the X coordinate in characterFeet to shift left/right
#    - Adjust the Y coordinate in characterFeet to change where feet are
# 3. If a character should float or sink:
#    - Add/modify entry in characterFloatingOffset
#
# EXAMPLE:
# For a character image that is 100x200 pixels:
# - Default feet position would be (50, 200) - center bottom
# - If feet are actually 10 pixels from the left: use (10, 200)
# - If character should float 15 pixels up: add to characterFloatingOffset with value -15
# ============================================================================

# Character "feet" positions - where the character's feet/bottom-middle are located within their sprite
# Format: (x_offset_from_left, y_offset_from_top)
# By default, feet are at (width/2, height), but can be adjusted manually for fine-tuning
characterFeet = {
    "r_abraize": (53, 252),
    "r_abraize2": (57, 226),
    "sr_abraize": (70, 209),
    "ssr_abraize": (87, 235),
    "r_trey": (52, 247),
    "sr_trey": (68, 263),
    "ssr_trey": (72, 291),
    "r_noah": (39, 214),
    "sr_noah": (61, 184),
    "r_freeman": (49, 241),
    "sr_freeman": (57, 206),
    "ssr_jayden": (56, 278),
    "r_stephen": (52, 215),
    "sr_stephen": (72, 222),
    "sr_homestuck": (117, 228),
    "ssr_scottie": (55, 283),
    "r_homestuck": (66, 239),
    "r_max": (66, 220),
    "r_jaiden": (49, 257),
    "sr_binktop": (88, 175),  # the foot he stands on (the other leg is drawn further back)
    "ssr_casey": (71, 261),  # the foot he stands on (the other leg is drawn further back)
    "ssr_steven": (91, 245),  # the middle between his feet
    "ssr_hazi": (91, 243),  # the middle between his feet
    "ssr_sam": (81, 240),  # the middle of the bottom of his cloak
    "ssr_aj": (90, 207),  # the middle between his feet
    "r_freeman2": (80, 190),  # the middle of his running stride (his feet are far apart)
}

# Special Y-axis adjustments for floating characters
# Negative values move character UP (floating effect)
# Positive values move character DOWN (sinking effect)
characterFloatingOffset = {
    "ssr_scottie": -20,  # Floating character - moves up 20 pixels
}

# Target ground positions for team slots on the battle screen
# These are the positions where character feet should be placed
# Format: (x, y) - coordinates on the background where feet touch the ground
# Note: These use 0-based indexing (slot_index 0-3 in code)
teamSlotGroundPositions = [
    (470, 450),  # Index 0 (Slot 1 in /viewteam) - Down
    (360, 380),  # Index 1 (Slot 2 in /viewteam) - Left
    (580, 360),  # Index 2 (Slot 3 in /viewteam) - Right
    (440, 340),  # Index 3 (Slot 4 in /viewteam) - Up
]

battle_skins = {}  # user id: {card: skin} they had on when their battle started (/skin equip), the battle picture uses them


def draw_battle_screen(user_id, scene_base, enemy_sprites, team, summoned=(), knocked_out=()):
    """The battle picture: the background (scene_base), the starting enemies (enemy_sprites = [(who, picture, spot)]),
    then the summoned enemies that are still standing (Garry's Mod's Addonshields, in their summonSpots from utils.py),
    then the team in front. Enemies and team members in knocked_out are left off (team members come back if they get
    back above 0 HP, like with Rewind). Saved as battle_screen_<user id>.png, the path is returned."""
    image = scene_base.copy()
    background_size = image.size

    # the starting enemies that are still standing (an enemy drawn as part of another one, the Giclops Head, goes when that one goes)
    drawn_with = {who: anchor for group in enemyGroups.values() for who, anchor in group.get("drawnWith", {}).items()}
    for who, picture, spot in enemy_sprites:
        if who not in knocked_out and drawn_with.get(who) not in knocked_out:
            enemy_image = Image.open(picture)
            image.paste(enemy_image, spot, enemy_image)

    # summoned enemies, the ones further back (higher up) first so the closer ones get drawn over them
    placed = []
    for kind, slot in summoned:
        layout = summonSpots.get(kind)
        if layout and os.path.exists(enemyImages.get(kind, "")):
            placed.append((layout["spots"][slot % len(layout["spots"])], kind, layout.get("scale", 1)))
    for spot, kind, scale in sorted(placed, key=lambda place: place[0][1]):
        summon_image = Image.open(enemyImages[kind])
        if scale != 1:
            summon_image = summon_image.resize((round(summon_image.width * scale), round(summon_image.height * scale)), Image.LANCZOS)
        image.paste(summon_image, spot, summon_image)

    # Place team characters dynamically based on their feet positions
    # Reverse order so slot 1 (index 0) is pasted last and appears on top
    for i, char_name in reversed(list(enumerate(team))):
        if char_name in characterImages and char_name not in knocked_out:
            skin = battle_skins.get(user_id, {}).get(char_name)  # the skin they put on with /skin equip
            char_image_path = skin["image"] if skin and os.path.exists(skin["image"]) else characterImages[char_name]
            if os.path.exists(char_image_path):
                char_image = Image.open(char_image_path)
                char_position = calculate_character_position(char_name, i, background_size, skin if char_image_path != characterImages[char_name] else None)
                image.paste(char_image, char_position, char_image)

    # save the combined image to a new file
    # save to new file based on discord id, example: battle_screen_123456789.png
    combined_image_path = f"./graphics/battle/battle_screen_{user_id}.png"
    image.save(combined_image_path)
    return combined_image_path


def calculate_character_position(char_name, slot_index, background_size, skin=None):
    """
    Calculate the paste position for a character based on their feet position.

    Args:
        char_name: Character identifier (e.g., "r_abraize")
        slot_index: Team slot index (0-3)
        background_size: Tuple of (width, height) of the background image

    Returns:
        Tuple of (x, y) coordinates where the character image should be pasted
    """
    # Get the target ground position for this slot
    target_x, target_y = teamSlotGroundPositions[slot_index]

    # Get the character's feet position within their sprite (an equipped skin has its own picture, and its own feet if its size is different)
    # If not defined, calculate default position from the image
    image_path = skin["image"] if skin else characterImages.get(char_name)
    if skin and skin.get("feet"):
        feet_x, feet_y = skin["feet"]
    elif char_name not in characterFeet:
        char_image_path = image_path
        if char_image_path and os.path.exists(char_image_path):
            char_img = Image.open(char_image_path)
            char_width, char_height = char_img.size
            # Default: bottom-middle of the image
            feet_x, feet_y = char_width // 2, char_height
        else:
            # Fallback if image doesn't exist
            feet_x, feet_y = 0, 0
    else:
        feet_x, feet_y = characterFeet[char_name]

    # Calculate where to paste the character so their feet align with the target
    paste_x = target_x - feet_x
    paste_y = target_y - feet_y

    # Apply floating offset if this character is a floater
    floating_offset = characterFloatingOffset.get(char_name, 0)
    paste_y += floating_offset

    # Prevent cutoff on the edges
    char_image_path = image_path
    if char_image_path and os.path.exists(char_image_path):
        char_img = Image.open(char_image_path)
        char_width, char_height = char_img.size

        # Ensure character doesn't go off the right edge
        if paste_x + char_width > background_size[0]:
            paste_x = background_size[0] - char_width

        # Ensure character doesn't go off the bottom edge
        if paste_y + char_height > background_size[1]:
            paste_y = background_size[1] - char_height

        # Ensure character doesn't go off the left edge
        if paste_x < 0:
            paste_x = 0

        # Ensure character doesn't go off the top edge
        if paste_y < 0:
            paste_y = 0

    return (int(paste_x), int(paste_y))

# ============================================================================
# BATTLE EMBED + BUTTONS
# ============================================================================
# battle.py does all of the battle logic, this part only shows it to the user:
#   - the embed shows everyone's hp, their buffs/debuffs and the battle log (updated after every turn)
#   - the buttons are the current character's abilities, target buttons (Options F / G), Skip and Retreat

BATTLE_TIMEOUT = 300  # seconds without a button press before the battle ends by itself
RELEASED_SHIFT = 130  # how far to the right of their usual spot foes released from the Ultimate Weapon stand

# reason numbers for endBattle() in battle.py
BATTLE_END_REASONS = {"retreat": 0, "defeat": 1, "victory": 2, "timeout": 3, "error": 4}

# text + embed color for every way a battle can end
BATTLE_ENDINGS = {
    "victory": ("🏆 **Victory!** Your team won the battle!", 0x2ecc71),
    "defeat": ("☠️ **Defeat...** Your whole team got knocked out.", 0xe74c3c),
    "retreat": ("🏳️ You retreated from the battle!", 0x95a5a6),
    "timeout": ("⌛ The battle ended because no buttons were pressed for 5 minutes.", 0x95a5a6),
    "error": ("⚠️ Something went wrong so the battle was ended. The error is in the bot console.", 0xe74c3c),
}


def hp_bar(hp, max_hp, length=10):
    """Text hp bar like ██████░░░░"""
    filled = round(length * hp / max_hp) if max_hp > 0 else 0
    if hp > 0:
        filled = max(1, filled)  # never looks empty while still standing
    return "█" * filled + "░" * (length - filled)


def format_battle_units(rows, hide_hp=False):
    """One line per character with their hp bar, plus a line under it for their buffs/debuffs.
    hide_hp (Noah's Larpometer) shows ??? instead of the hp bar and numbers."""
    lines = []
    for row in rows:
        if not row["alive"]:
            lines.append(f"~~{row['name']}~~ 💀")
            continue
        marker = "▶ " if row["current"] else ""
        hp = "`??????????` ???" if hide_hp else f"`{hp_bar(row['hp'], row['maxHp'])}` {row['hp']}/{row['maxHp']}"
        lines.append(f"{marker}**{row['name']}** {hp}")
        if row.get("stats"):  # Cheegsprite's stats are always shown (enemyStatsShown in utils.py)
            lines.append("   📊 " + " · ".join(f"{stat} {value}" for stat, value in row["stats"].items()))
        if row["effects"]:
            effects = row["effects"] if len(row["effects"]) <= 150 else row["effects"][:147] + "..."
            lines.append(f"   ↳ {effects}")
    return "\n".join(lines)[:1024] or "\u200b"


def newest_lines(lines, limit=1024):
    """Embed fields can only hold 1024 characters, so keep the newest log lines that fit."""
    kept, size = [], 0
    for line in reversed(lines):
        if len(line) > limit:
            line = line[:limit - 3] + "..."
        if size + len(line) + 1 > limit:
            break
        kept.append(line)
        size += len(line) + 1
    return "\n".join(reversed(kept)) or "\u200b"


def build_battle_embed(user_id, enemy_name, prompt=None, ending=None):
    """The battle embed: whose turn it is, hp of both teams, the battle log and the battle screen image."""
    summary = getBattleSummary(user_id)
    embed = discord.Embed(title=f"⚔️ Battle vs {enemy_name} — Round {max(1, summary['round'])}", color=0x3f48cc)  # (0 = the Heroes' turn before round 1)
    if ending:
        embed.description, embed.colour = BATTLE_ENDINGS[ending]
    else:
        embed.description = prompt or f"It's **{summary['turn']}**'s turn, pick an ability!"
    embed.add_field(name="Your Team", value=format_battle_units(summary["players"], summary["hideHP"]), inline=False)
    enemies_text = format_battle_units(summary["enemies"], summary["hideHP"])
    if summary["field"]:
        enemies_text = (enemies_text + "\n" + summary["field"])[:1024]
    embed.add_field(name="Enemies", value=enemies_text, inline=False)
    embed.add_field(name="Battle Log", value=newest_lines(summary["log"]), inline=False)
    # the image is already attached to the message, pointing at it again keeps it inside the embed after edits
    embed.set_image(url=f"attachment://battle_screen_{user_id}.png")
    embed.set_footer(text="(2t) = turns left • The battle ends after 5 minutes without a button press")
    return embed


# it seems that you need to have a "view" to allow buttons
class BattleView(discord.ui.View):
    """Buttons for one battle. They get rebuilt every turn from what battle.py says the current character can do."""

    def __init__(self, user_id: int, enemy_name: str, grist_reward: int = 0, enemy_kind: str = None):
        super().__init__(timeout=BATTLE_TIMEOUT)
        self.user_id = user_id
        self.enemy_name = enemy_name
        self.grist_reward = grist_reward  # Grist for winning (gristRewards in utils.py)
        self.enemy_kind = enemy_kind      # the /battle choice ("Jack Noir"), items with that drop_from can drop
        self.last_interaction = None  # newest interaction on this battle, used to edit the message if the battle times out
        self.layout = 0               # goes up every time the buttons change so clicks on old buttons get ignored
        self.scene = None             # (background + starting enemies, team) from /battle, for drawing the picture again
        self.drawn_scene = ([], [])   # what the picture shows right now: (summoned enemies, who is knocked out)
        self.show_ability_buttons()

    def show_ability_buttons(self):
        """Row 1: the current character's abilities (greyed out while on cooldown), under it: Skip and Retreat (Absorb too with the Ultimate Weapon)."""
        self.layout += 1
        self.clear_items()
        for index, ability in enumerate(getAbilityButtons(self.user_id)):
            label = ability["name"] if ability["ready"] else f"{ability['name']} ({ability['note']})"
            button = discord.ui.Button(label=label[:80], style=discord.ButtonStyle.primary, disabled=not ability["ready"], row=0)
            button.callback = self.ability_pressed(index, self.layout)
            self.add_item(button)
        self.add_retreat_button()

    def show_target_buttons(self, ability_index, targets):
        """Options F / G: one button per possible target, plus Back, Skip and Retreat."""
        self.layout += 1
        self.clear_items()
        for index, (unit, name) in enumerate(targets):
            button = discord.ui.Button(label=name[:80], style=discord.ButtonStyle.success, row=index // 5)
            button.callback = self.target_pressed(ability_index, unit, self.layout)
            self.add_item(button)
        back = discord.ui.Button(label="Back", style=discord.ButtonStyle.secondary, row=4)
        back.callback = self.back_pressed(self.layout)
        self.add_item(back)
        self.add_retreat_button()

    def add_retreat_button(self):
        # Skip goes right before Retreat so it sits directly to its left
        skip = discord.ui.Button(label="Skip", style=discord.ButtonStyle.success, row=4)
        skip.callback = self.skip_pressed(self.layout)
        self.add_item(skip)
        retreat = discord.ui.Button(label="Retreat", style=discord.ButtonStyle.danger, row=4)
        retreat.callback = self.retreat_pressed
        self.add_item(retreat)
        # Absorb / Release, only there when the Ultimate Weapon is equipped
        absorb_state = absorbButton(self.user_id)
        if absorb_state:
            absorb = discord.ui.Button(label=absorb_state[0], style=discord.ButtonStyle.secondary, disabled=not absorb_state[1], row=4)
            absorb.callback = self.absorb_pressed(self.layout)
            self.add_item(absorb)
        # Shuffle Enemies, only there with the 3 in the Morning Dress (once per battle)
        shuffle_state = shuffleButton(self.user_id)
        if shuffle_state is not None:
            shuffle = discord.ui.Button(label="Shuffle Enemies", style=discord.ButtonStyle.secondary, disabled=not shuffle_state, row=4)
            shuffle.callback = self.shuffle_pressed(self.layout)
            self.add_item(shuffle)

    async def check_press(self, interaction: discord.Interaction, layout=None):
        """Only the person battling can press the buttons, and only the newest ones."""
        if interaction.user.id != self.user_id:
            await interaction.response.send_message("This is not your battle!", ephemeral=True)
            return False
        if not battleExists(self.user_id) or (layout is not None and layout != self.layout):
            await interaction.response.send_message("Those buttons are out of date!", ephemeral=True)
            return False
        self.last_interaction = interaction
        return True

    def ability_pressed(self, ability_index, layout):
        async def callback(interaction: discord.Interaction):
            if not await self.check_press(interaction, layout):
                return
            # moves with Option F / G need a target picked first when there is more than 1 choice
            targets = getTargetChoices(self.user_id, ability_index)
            if targets:
                ability_name = getAbilityButtons(self.user_id)[ability_index]["name"]
                self.show_target_buttons(ability_index, targets)
                embed = build_battle_embed(self.user_id, self.enemy_name, prompt=f"Who should **{ability_name}** target?")
                await interaction.response.edit_message(embed=embed, view=self)
                return
            await self.take_turn(interaction, ability_index, None)
        return callback

    def target_pressed(self, ability_index, target, layout):
        async def callback(interaction: discord.Interaction):
            if not await self.check_press(interaction, layout):
                return
            await self.take_turn(interaction, ability_index, target)
        return callback

    def back_pressed(self, layout):
        async def callback(interaction: discord.Interaction):
            if not await self.check_press(interaction, layout):
                return
            self.show_ability_buttons()
            await interaction.response.edit_message(embed=build_battle_embed(self.user_id, self.enemy_name), view=self)
        return callback

    def skip_pressed(self, layout):
        async def callback(interaction: discord.Interaction):
            if not await self.check_press(interaction, layout):
                return
            # an Option Z move: only the current character's action is skipped, then the battle carries on like after any move
            await self.take_turn(interaction, "skip", None)
        return callback

    def absorb_pressed(self, layout):
        async def callback(interaction: discord.Interaction):
            if not await self.check_press(interaction, layout):
                return
            foes = absorbedFoes(self.user_id)
            pressAbsorb(self.user_id)
            if getBattleResult(self.user_id):
                await self.finish(interaction, "victory")
                return
            # Release: the foes stand in front of the enemies of this fight
            released = []
            for foe in foes:
                picture = {"Ruffian1": "RuffianBack", "Ruffian2": "RuffianFront"}.get(foe, enemyKind(foe))
                x, y = next((group["spots"][foe] for group in enemyGroups.values() if foe in group.get("spots", {})), enemySpots.get(picture, (0, 0)))
                released.append((f"Released {foe}", enemyImages[picture], (x + RELEASED_SHIFT, y)))
            self.scene = (self.scene[0], self.scene[1] + released, self.scene[2])
            self.drawn_scene = None  # so it gets drawn again
            self.show_ability_buttons()
            await interaction.response.edit_message(embed=build_battle_embed(self.user_id, self.enemy_name), view=self, **self.redraw_scene())
        return callback

    def shuffle_pressed(self, layout):
        async def callback(interaction: discord.Interaction):
            if not await self.check_press(interaction, layout):
                return
            pressShuffle(self.user_id)
            self.show_ability_buttons()
            await interaction.response.edit_message(embed=build_battle_embed(self.user_id, self.enemy_name), view=self)
        return callback

    async def retreat_pressed(self, interaction: discord.Interaction):
        """Retreat button to end the battle."""
        if not await self.check_press(interaction):
            return
        await self.finish(interaction, "retreat")

    async def take_turn(self, interaction, ability_index, target):
        # battle.py does the move, then the rest of the turn order (enemy turn + end of round included)
        advanceBattle(self.user_id, ability_index, target)
        result = getBattleResult(self.user_id)
        if result:
            await self.finish(interaction, result)
            return
        self.show_ability_buttons()
        await interaction.response.edit_message(embed=build_battle_embed(self.user_id, self.enemy_name), view=self, **self.redraw_scene())

    async def finish(self, interaction, ending):
        embed = build_battle_embed(self.user_id, self.enemy_name, ending=ending)  # before battle.py throws the battle away
        scene = self.redraw_scene()
        embed.description += self.end_battle(ending)
        await interaction.response.edit_message(embed=embed, view=self, **scene)

    def update_scene(self):
        """Draws the battle picture again when summoned enemies (Garry's Mod's Addonshields) showed up or went away,
        or anyone was defeated (their sprite goes) or a team member got back above 0 HP (Rewind brings it back),
        or the team's order changed (Jade's Spatial Shuffle).
        Returns the picture's path, or None when nothing changed."""
        if not self.scene or not battleExists(self.user_id):
            return None
        summary = getBattleSummary(self.user_id)
        knocked_out = [row["unit"] for row in summary["players"] + summary["enemies"] if not row["alive"]]
        drawn = (summary["summoned"], knocked_out)
        team = [row["unit"] for row in summary["players"]]
        if drawn == self.drawn_scene and team == self.scene[2]:
            return None
        self.drawn_scene = drawn
        self.scene = (*self.scene[:2], team)
        return draw_battle_screen(self.user_id, *self.scene, *drawn)

    def redraw_scene(self):
        """The new battle picture for edit_message, or nothing when the picture didn't change."""
        path = self.update_scene()
        return {"attachments": [discord.File(path)]} if path else {}

    def end_battle(self, ending):
        """Cleans up the battle in battle.py, sets inBattle back to false and disables every button.
        A victory also gives the Grist reward, the text about it is returned for the embed."""
        # grist_bonus items (Noah's Larpometer), asked before battle.py throws the battle (and its equipped item) away
        bonus, bonus_item = gristBonus(self.user_id, self.grist_reward)
        stolen = stolenGrist(self.user_id)  # the Conquistador's Loot & Pillage, also asked before the battle is thrown away
        absorbed = absorbedFoes(self.user_id)  # the Ultimate Weapon, this too
        record = achievement_helper.snapshot(self.user_id)  # what happened in the battle, for achievements (this too)
        if battleExists(self.user_id):
            endBattle(self.user_id, BATTLE_END_REASONS[ending])
        # set in mongodb battle over (and add the Grist in the same update when they won)
        update = {"$set": {"inBattle": False}}
        reward_text = ""
        if ending == "victory" and self.grist_reward:
            update["$inc"] = {"grist": self.grist_reward + bonus}
            note_text = f" (+{bonus} from **{itemTitle(bonus_item)}**)" if bonus else ""
            reward_text = f"\n💰 You got **{self.grist_reward + bonus}** Grist{note_text}! Spend it in **/shop item**."
        # the Conquistador's Loot & Pillage: beating him gets all the looted Grist back, otherwise it is gone (never below 0 Grist)
        if stolen and ending == "victory":
            reward_text += f"\n💰 You took back the **{stolen}** Grist **{self.enemy_kind}** looted!"
        elif stolen and ending != "error":
            grist = (inventory_collection.find_one({"user_id": self.user_id}) or {}).get("grist", 0)
            lost = max(0, min(stolen, grist))
            if lost:
                update["$inc"] = {"grist": -lost}
            reward_text += f"\n💸 **{self.enemy_kind}** got away with **{lost}** of your Grist."
        # the Ultimate Weapon: what is inside it only changes when they win (a released foe goes back in otherwise)
        if ending == "victory" and absorbed is not None:
            update["$set"]["absorbed"] = absorbed
            if absorbed:
                reward_text += f"\n⚜️ Absorbed: **{foeNames(absorbed)}**. Every enemy you fight gets their base ATK, DEF and EVA until you **Release** them."
        inventory_collection.update_one(
            {"user_id": self.user_id},
            update
        )
        # items that can drop from this enemy (their drop_from), only given if they don't own it yet (1 of each item)
        drops = []
        if ending == "victory":
            for dropped in rollItemDrops(self.enemy_kind):
                drops.append(dropped["name"])
                if dropped["effect"] == "grist_chest":  # the Stolen Grist Cache: the Grist inside goes straight to the player, every time
                    inventory_collection.update_one({"user_id": self.user_id}, {"$inc": {"grist": int(dropped["amount"])}})
                    reward_text += f"\n🎁 **{self.enemy_kind}** dropped the **{itemTitle(dropped)}**! It had **{int(dropped['amount'])}** Grist inside."
                    continue
                got = inventory_collection.update_one(
                    {"user_id": self.user_id, "items": {"$ne": dropped["name"]}},
                    {"$push": {"items": dropped["name"]}}
                )
                if got.modified_count:
                    reward_text += f"\n🎁 **{self.enemy_kind}** dropped **{itemTitle(dropped)}**! Put it on your team with **/item equip**."
        # achievements: the new ones this battle earned, and their rewards (achievement_helper.py)
        reward_text += achievement_helper.award(inventory_collection, self.user_id, record, ending, drops)
        for item in self.children:
            item.disabled = True
        self.stop()
        return reward_text

    async def on_timeout(self):
        if not battleExists(self.user_id):
            return
        embed = build_battle_embed(self.user_id, self.enemy_name, ending="timeout")
        embed.description += self.end_battle("timeout")  # says how much Grist the Conquistador got away with
        if self.last_interaction:
            try:
                await self.last_interaction.edit_original_response(embed=embed, view=self)
            except discord.HTTPException as error:
                print("Could not update the timed out battle message:", error)

    async def on_error(self, interaction: discord.Interaction, error: Exception, item):
        # a bug in the battle code ends the battle instead of leaving the user stuck "in battle"
        print(f"Battle error for user {self.user_id}:")
        traceback.print_exception(type(error), error, error.__traceback__)
        embed = None
        if battleExists(self.user_id):
            try:
                embed = build_battle_embed(self.user_id, self.enemy_name, ending="error")
            except Exception:
                embed = None
        self.end_battle("error")
        try:
            if interaction.response.is_done():
                await interaction.followup.send(BATTLE_ENDINGS["error"][0], ephemeral=True)
            elif embed:
                await interaction.response.edit_message(embed=embed, view=self)
            else:
                await interaction.response.edit_message(content=BATTLE_ENDINGS["error"][0], view=self)
        except discord.HTTPException:
            pass


async def enemy_autocomplete(interaction: discord.Interaction, current: str):
    """The enemies in the category already picked in /battle (all of them if none is picked yet)."""
    category = interaction.namespace.categories
    typed = current.strip().lower().replace("’", "'")  # phones type ’
    return [
        app_commands.Choice(name=enemy, value=enemy)
        for name, enemies in battleCategories.items() if category == name or category not in battleCategories
        for enemy in enemies if typed in enemy.lower()
    ][:25]


@bot.tree.command(name = "battle")
@app_commands.describe(categories="Which kind of enemy to fight", enemy="Which enemy to fight")
@app_commands.choices(categories=[app_commands.Choice(name=name, value=name) for name in battleCategories])
@app_commands.autocomplete(enemy=enemy_autocomplete)
async def battle(interaction: discord.Interaction, categories: app_commands.Choice[str], enemy: str):
    """Battle an Enemy"""
    # the enemy has to be in the picked category (the menu gives its exact name, typing it out works too)
    typed, enemies = enemy.strip(), battleCategories[categories.value]
    enemy = next((name for name in enemies if name.lower() == typed.lower().replace("’", "'")), None)
    if enemy is None:
        typed = discord.utils.escape_mentions(discord.utils.escape_markdown(typed[:100]))
        names = ", ".join(f"**{name}**" for name in enemies)
        await interaction.response.send_message(f"There is no **{typed}** in **{categories.name}**. Pick one of these: {names}", ephemeral=True)
        return

    # Get user's team
    user_data = inventory_collection.find_one({"user_id": interaction.user.id})
    if not user_data:
        await interaction.response.send_message(f"{interaction.user.mention} No inventory data found. Please contact an Admin immediately.")
        return

    # Check if user is already in a battle
    if user_data.get("inBattle", False):
        await interaction.response.send_message("You are already in a battle! Please finish your current battle before starting a new one.", ephemeral=True)
        return

    team = user_data.get("team", [])
    if len(team) < 1:
        await interaction.response.send_message("You are not ready to fight!\nSet a team first using the /team command otherwise you will perish!")
        return

    # characters that were recycled after the team was set, or that have no battle abilities yet (like the secret character)
    # used to crash the battle or let people fight with characters they don't own anymore
    inventory = user_data.get("inventory", {})
    not_owned = [char for char in team if inventory.get(char, 0) < 1]
    cant_fight = [char for char in team if char not in characterAbilities]
    if not_owned or cant_fight:
        problems = [f"You don't own **{characterTitles.get(char, char)}** anymore." for char in not_owned]
        problems += [f"**{characterTitles.get(char, char)}** can't battle yet." for char in cant_fight if char not in not_owned]
        await interaction.response.send_message("\n".join(problems) + "\nPick a new team with the /team command first!")
        return

    # Garry's Mod has his own background (enemyBackgrounds in utils.py), every other fight is on purple2
    background_file = backgrounds[enemyBackgrounds.get(enemy, DEFAULT_BACKGROUND)]

    # comnbine background and sprite images ontop one another using PIL
    background_image = Image.open(background_file)

    # Place enemies first (in the background layer)
    # each one is kept as (who, picture, spot) instead of being stuck onto the background, so draw_battle_screen can
    # leave it out once it is defeated
    enemy_count = 1  # Default to 1 enemy
    enemyList = []
    enemy_sprites = []

    if enemy in enemyGroups and enemyGroups[enemy].get("random"):
        # a new line-up every fight (Sweep): every position rolls which enemy it is, copies of the same one get numbered
        group = enemyGroups[enemy]
        kinds = []
        for options in group["random"]:
            roll, total = random.random(), 0
            kinds.append(next((kind for kind, chance in options if roll < (total := total + chance)), options[-1][0]))
        numbers = Counter()
        for kind in kinds:
            numbers[kind] += 1
            enemyList.append(f"{kind}{numbers[kind]}" if kinds.count(kind) > 1 else kind)
        # where they stand: the others have their own spot, the Imp Gaggles take the free imp spots (the furthest right one first)
        formation = group["formation"]
        blocked = {spot for kind in kinds for spot in formation["blocks"].get(kind, [])}
        free = [spot for spot in formation["impOrder"] if spot not in blocked]
        placed = {}
        for name, kind in reversed(list(zip(enemyList, kinds))):
            placed[kind if kind in formation["spots"] else (free.pop(0) if free else formation["impOrder"][-1])] = (name, kind)
        enemy_sprites += [(placed[spot][0], enemyImages[placed[spot][1]], xy) for spot, xy in formation["spots"].items() if spot in placed]
    elif enemy in enemyGroups:
        # several different enemies at once (Heroes of Legend)
        enemyList += enemyGroups[enemy]["enemies"]
        enemy_sprites += [(name, enemyImages[name], spot) for name, spot in enemyGroups[enemy]["spots"].items()]
    elif enemy == "Grunt":
        enemy_sprites.append((enemy, enemyImages[enemy], enemySpots[enemy]))
        enemyList.append(enemy)
    elif enemy == "Ruffian":
        # 50/50 if 2 or 1 ruffians show up
        roll = random.random()
        if roll < 0.5:
            enemy_count = 2
            enemy_sprites.append(("Ruffian1", enemyImages["RuffianBack"], enemySpots["RuffianBack"]))
            enemy_sprites.append(("Ruffian2", enemyImages["RuffianFront"], enemySpots["RuffianFront"]))
            for i in range(enemy_count):
                enemyList.append(f"Ruffian{i+1}")
        else:
            enemy_sprites.append(("Ruffian1", enemyImages["RuffianBack"], enemySpots["RuffianSolo"]))
            enemyList.append("Ruffian1")
    else:
        enemy_sprites.append((enemy, enemyImages[enemy], enemySpots[enemy]))
        enemyList.append(enemy)

    for a in enemyList:
        print("ENEMY IN LIST:", a)

    # the background is kept on its own, so the enemies, the enemies summoned later (Garry's Mod's Addonshields) and the
    # team can be drawn on top of it again whenever someone goes down or comes back (draw_battle_screen)
    scene_base = background_image.copy()
    battle_skins[interaction.user.id] = equipped_skins(user_data)  # skins are locked in when the battle starts
    combined_image_path = draw_battle_screen(interaction.user.id, scene_base, enemy_sprites, team)

    # battle.py sets up the turn order, hp and abilities for this user's battle (plus the equipped item's bonuses)
    startBattle(interaction.user.id, team, enemyList, user_data.get("equipped_item"), user_data.get("absorbed", []), enemy)
    # set inbattle in mongodb
    inventory_collection.update_one(
        {"user_id": interaction.user.id},
        {"$set": {"inBattle": True}, "$inc": {f"fought.{enemy}": 1}}  # fought = /profile's most fought enemies
    )

    enemy_title = enemy if len(enemyList) == 1 or enemy in enemyGroups else f"{len(enemyList)} {enemy}s"
    # Grist for winning comes from gristRewards in utils.py ("Ruffian x2" when 2 ruffians showed up)
    reward_name = enemy if len(enemyList) == 1 or enemy in enemyGroups else f"{enemy} x{len(enemyList)}"
    if reward_name not in gristRewards:
        print(f"No Grist reward for {reward_name!r} in gristRewards (utils.py), winning this battle gives 0 Grist")
    grist_reward = gristRewards.get(reward_name, 0)
    if isinstance(grist_reward, dict):  # Sweep: the Grist of every enemy in the line-up, added up
        grist_reward = sum(grist_reward.get(enemyKind(name), 0) for name in enemyList)
    battle_view = BattleView(interaction.user.id, enemy_title, grist_reward, enemy)
    battle_view.scene = (scene_base, enemy_sprites, team)  # for drawing the picture again when someone goes down or gets summoned
    battle_view.update_scene()  # someone can already be down before round 1 is shown (an item made the team skip turns)
    battle_embed = build_battle_embed(interaction.user.id, enemy_title)
    opening_result = getBattleResult(interaction.user.id)
    if opening_result:
        # the battle can already be over when it starts, if an item (Protein Brick) made the team skip turns until they lost
        battle_embed = build_battle_embed(interaction.user.id, enemy_title, ending=opening_result)
        battle_embed.description += battle_view.end_battle(opening_result)
    try:
        await interaction.response.send_message(file=discord.File(combined_image_path), embed=battle_embed, view=battle_view)
    except Exception:
        battle_view.end_battle("error")  # don't leave the user stuck "in battle" if the message never got sent
        raise
    battle_view.last_interaction = interaction


# ============================================================================
# /trade: give characters to another player, and maybe get some of theirs back
# ============================================================================
# Discord can only show an ephemeral message to the person who used the command, so the other player gets the offer in a DM
# (or in the channel the command was used in, with only their buttons working, if their DMs are closed).
# Nothing moves until they press Yes, and both inventories get checked again right then

TRADE_TIMEOUT = 600  # seconds the other player has to answer (Discord only lets the bot tell the sender for 15 minutes)


def find_character(typed):
    """The dev name of a character typed in /trade (the menus give the dev name, typing the full title works too), or None."""
    typed = (typed or "").strip().lower()
    return next((char for char, title in characterTitles.items() if typed in (char, title.lower())), None)


def trade_text(char, quantity):
    return f"**{quantity}x {characterTitles[char]}**" if char else "nothing"


def owned_choices(user_data, current):
    """Menu entries for the characters a player owns, like "[Seeker of Silence] Treyvaughn Lewis (x2)"."""
    typed = current.strip().lower()
    return [app_commands.Choice(name=f"{characterTitles[char]} (x{count})"[:100], value=char)
            for char, count in (user_data or {}).get("inventory", {}).items()
            if count > 0 and char in characterTitles and typed in characterTitles[char].lower()][:25]


async def trade_char_autocomplete(interaction: discord.Interaction, current: str):
    """char: the characters the player using /trade owns."""
    return owned_choices(inventory_collection.find_one({"user_id": interaction.user.id}), current)


async def trade_expect_autocomplete(interaction: discord.Interaction, current: str):
    """expect: None (a gift), then the characters the picked player owns (every character until a player is picked)."""
    other = interaction.namespace.user
    typed = current.strip().lower()
    choices = [app_commands.Choice(name="None (it's a gift)", value="none")] if typed in "none (it's a gift)" else []
    if other is None:
        choices += [app_commands.Choice(name=characterTitles[char], value=char) for char in characterTitles if typed in characterTitles[char].lower()]
    else:
        choices += owned_choices(inventory_collection.find_one({"user_id": other.id}), current)
    return choices[:25]


def do_trade(sender_id, receiver_id, giving, quantity, wanting, want_quantity):
    """Moves the characters. Returns None when it worked, otherwise whose characters were missing (then nothing moved).
    Every step only happens if they still have enough, so 2 trades of the same character can't both go through."""
    took = inventory_collection.update_one({"user_id": sender_id, f"inventory.{giving}": {"$gte": quantity}},
                                           {"$inc": {f"inventory.{giving}": -quantity}})
    if not took.modified_count:
        return "sender"
    if wanting:
        took_back = inventory_collection.update_one({"user_id": receiver_id, f"inventory.{wanting}": {"$gte": want_quantity}},
                                                    {"$inc": {f"inventory.{wanting}": -want_quantity}})
        if not took_back.modified_count:
            inventory_collection.update_one({"user_id": sender_id}, {"$inc": {f"inventory.{giving}": quantity}})  # gives it back
            return "receiver"
        inventory_collection.update_one({"user_id": sender_id}, {"$inc": {f"inventory.{wanting}": want_quantity}})
    inventory_collection.update_one({"user_id": receiver_id}, {"$inc": {f"inventory.{giving}": quantity}})
    # a character someone has none of left goes out of their inventory and off their team (like /recycle)
    for user_id, char in ((sender_id, giving), (receiver_id, wanting)):
        if char:
            inventory_collection.update_one({"user_id": user_id, f"inventory.{char}": {"$lte": 0}},
                                            {"$unset": {f"inventory.{char}": ""}, "$pull": {"team": char}})
    # getting an SSR in a trade counts as having had one (apply_pity)
    for user_id, char in ((receiver_id, giving), (sender_id, wanting)):
        if char and getRarity(char) in HIGH_RARITIES:
            inventory_collection.update_one({"user_id": user_id}, {"$set": {"pity_done": True}})
    return None


class TradeView(discord.ui.View):
    """The Yes / No buttons the other player gets. Only they can press them, once."""

    def __init__(self, request, receiver, giving, quantity, wanting, want_quantity):
        super().__init__(timeout=TRADE_TIMEOUT)
        self.request = request          # the /trade interaction, to tell the sender how it went
        self.sender, self.receiver = request.user, receiver
        self.giving, self.quantity, self.wanting, self.want_quantity = giving, quantity, wanting, want_quantity
        self.message = None             # the message with the buttons
        self.answered = False

    async def interaction_check(self, interaction: discord.Interaction):
        if interaction.user.id != self.receiver.id:
            await interaction.response.send_message("This trade request isn't for you!", ephemeral=True)
            return False
        return not self.answered

    async def tell_sender(self, text):
        try:
            await self.request.followup.send(text, ephemeral=True)
        except discord.HTTPException as error:
            print("Couldn't tell the sender how the trade went:", error)

    @discord.ui.button(label="Yes", style=discord.ButtonStyle.green)
    async def yes_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.answered = True
        self.stop()
        missing = do_trade(self.sender.id, self.receiver.id, self.giving, self.quantity, self.wanting, self.want_quantity)
        gets, gives = trade_text(self.giving, self.quantity), trade_text(self.wanting, self.want_quantity)
        if missing == "sender":
            text = f"The trade didn't happen: **{self.sender.display_name}** doesn't have {gets} anymore."
        elif missing == "receiver":
            text = f"The trade didn't happen: you don't have {gives} anymore."
        else:
            text = f"Trade complete! You got {gets}" + (f" and gave {gives}." if self.wanting else ".")
        await interaction.response.edit_message(content=text, embed=None, view=None)
        if missing == "sender":
            await self.tell_sender(f"**{self.receiver.display_name}** said yes to your trade, but you don't have {gets} anymore, so nothing was traded.")
        elif missing == "receiver":
            await self.tell_sender(f"**{self.receiver.display_name}** said yes to your trade, but they don't have {gives} anymore, so nothing was traded.")
        else:
            await self.tell_sender(f"**{self.receiver.display_name}** accepted your trade! You gave {gets}" + (f" and got {gives}." if self.wanting else "."))

    @discord.ui.button(label="No", style=discord.ButtonStyle.red)
    async def no_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.answered = True
        self.stop()
        await interaction.response.edit_message(content="The trade request was denied.", embed=None, view=None)
        await self.tell_sender(f"**{self.receiver.display_name}** denied your trade request.")

    async def on_timeout(self):
        if self.answered or not self.message:
            return
        try:
            await self.message.edit(content="The trade request expired.", embed=None, view=None)
        except discord.HTTPException:
            pass
        await self.tell_sender(f"**{self.receiver.display_name}** didn't answer your trade request in time, so nothing was traded.")


@bot.tree.command(name="trade")
@app_commands.describe(user="Who to trade with", char="The character you give", quantity="How many of it you give",
                       expect="The character you want back (None = it's a gift)",
                       expectquantity="How many of it you want back (leave it empty for 1, or when it's a gift)")
@app_commands.autocomplete(char=trade_char_autocomplete, expect=trade_expect_autocomplete)
async def trade(interaction: discord.Interaction, user: discord.User, char: str, quantity: app_commands.Range[int, 1, 10000],
                expect: str, expectquantity: app_commands.Range[int, 1, 10000] = None):
    """Trade your characters with another player"""
    async def refuse(text):
        await interaction.response.send_message(text, ephemeral=True)

    def shown(typed):
        return discord.utils.escape_mentions(discord.utils.escape_markdown(typed.strip()[:100]))

    if user.bot:
        return await refuse("You can't trade with a bot.")
    if user.id == interaction.user.id:
        return await refuse("You can't trade with yourself.")
    giving = find_character(char)
    if not giving:
        return await refuse(f"There's no character called **{shown(char)}**. Pick one from the **char** menu.")
    gift = expect.strip().lower() in ("none", "nothing", "")
    wanting = None if gift else find_character(expect)
    if not gift and not wanting:
        return await refuse(f"There's no character called **{shown(expect)}**. Pick one from the **expect** menu, or None for a gift.")
    want_quantity = 0 if gift else expectquantity or 1

    sender_data = inventory_collection.find_one({"user_id": interaction.user.id})
    if not sender_data:
        return await refuse(f"{interaction.user.mention} No inventory data found. Please contact an Admin immediately.")
    have = sender_data.get("inventory", {}).get(giving, 0)
    if have < quantity:
        return await refuse(f"You only have **{have}x {characterTitles[giving]}**, so you can't give {quantity}.")
    add_new_player(user)  # in case they never used the bot yet
    if wanting:
        theirs = (inventory_collection.find_one({"user_id": user.id}) or {}).get("inventory", {}).get(wanting, 0)
        if theirs < want_quantity:
            return await refuse(f"**{user.display_name}** only has **{theirs}x {characterTitles[wanting]}**, so they can't give {want_quantity}.")

    await interaction.response.defer(ephemeral=True)
    view = TradeView(interaction, user, giving, quantity, wanting, want_quantity)
    embed = discord.Embed(title=f"Trade request from {interaction.user.display_name}",
                          description=f"{interaction.user.mention} wants to trade with you. Are you sure you want to accept?", color=0x3f48cc)
    embed.add_field(name="You get", value=trade_text(giving, quantity), inline=False)
    embed.add_field(name="You give", value=trade_text(wanting, want_quantity) if wanting else "Nothing, it's a gift", inline=False)
    if interaction.guild:
        embed.set_footer(text=f"Sent in {interaction.guild.name} • the request expires in {TRADE_TIMEOUT // 60} minutes")
    where = "in their DMs"
    try:
        view.message = await user.send(embed=embed, view=view)
    except discord.HTTPException:
        # their DMs are closed: the request goes in this channel, only they can press the buttons
        try:
            if not interaction.guild or not interaction.channel:
                raise discord.ClientException("no channel to send it in")
            view.message = await interaction.channel.send(content=user.mention, embed=embed, view=view)
            where = "in this channel (their DMs are closed)"
        except (discord.HTTPException, discord.ClientException):
            view.stop()
            await interaction.followup.send(f"Couldn't send the trade request to **{user.display_name}**. Their DMs are closed and the bot can't post in this channel.", ephemeral=True)
            return
    await interaction.followup.send(f"Sent your trade request to **{user.display_name}** {where}: you give {trade_text(giving, quantity)}"
                                    + (f" and get {trade_text(wanting, want_quantity)}." if wanting else " as a gift.")
                                    + f" They have {TRADE_TIMEOUT // 60} minutes to answer.", ephemeral=True)


# ============================================================================
# /shop premium and /skin equip: skins for the characters, bought with Boondollars (skinList in utils.py)
# ============================================================================
def skin_id(skin):
    return f"{skin['char']}:{skin['name']}"  # how a bought skin is saved in the player's "skins" list


def skin_title(skin):
    return f"{characterTitles.get(skin['char'], skin['char'])} - {skin['name']}"


def equipped_skins(user_data):
    """{card: skin} for the skins the player has on (only ones they bought that still exist), the battle picture uses these."""
    owned = set((user_data or {}).get("skins") or [])
    on = (user_data or {}).get("equipped_skins") or {}
    return {skin["char"]: skin for skin in skinList if on.get(skin["char"]) == skin["name"] and skin_id(skin) in owned}


class SkinShopView(discord.ui.View):
    """/shop premium: 1 skin per page. ◀ and ▶ go through them (round and round), Purchase buys the one on the page."""

    def __init__(self, user_id):
        super().__init__(timeout=600)
        self.user_id, self.page = user_id, 0
        self.shop_interaction = None  # to grey out the buttons when they time out

    def page_message(self, note=""):
        """The embed and picture of the skin on this page (the player's Boondollars are read fresh every time)."""
        user_data = inventory_collection.find_one({"user_id": self.user_id}) or {}
        skin = skinList[self.page]
        owned = skin_id(skin) in (user_data.get("skins") or [])
        status = ("\n✅ You own this skin" + (", and it's on." if equipped_skins(user_data).get(skin["char"]) is skin else ". Put it on with **/skin equip**.")
                  if owned else "")
        embed = discord.Embed(title=skin_title(skin), color=0x3f48cc,
                              description=f"💎 **{skin['price']}** Boondollars\nYou have **{user_data.get('boondollars', 0)}** Boondollars.{status}{note}")
        embed.set_footer(text=f"Skin {self.page + 1}/{len(skinList)}")
        self.purchase.label = "Owned" if owned else f"Purchase ({skin['price']} Boondollars)"
        self.purchase.disabled = owned
        files = []
        if os.path.exists(skin["image"]):
            # the skin on a grey background (pictureBackground in utils.py), so its black lines don't vanish into Discord's dark background
            sprite = Image.open(skin["image"]).convert("RGBA")
            picture = Image.new("RGBA", (sprite.width + 32, sprite.height + 32), (*pictureBackground, 255))
            picture.paste(sprite, (16, 16), sprite)
            buffer = io.BytesIO()
            picture.save(buffer, "PNG")
            buffer.seek(0)
            embed.set_image(url="attachment://skin.png")
            files = [discord.File(buffer, filename="skin.png")]
        return embed, files

    async def show(self, interaction, note=""):
        if interaction.user.id != self.user_id:
            await interaction.response.send_message("This isn't your shop! Use **/shop premium** to open yours.", ephemeral=True)
            return
        embed, files = self.page_message(note)
        await interaction.response.edit_message(embed=embed, attachments=files, view=self)

    @discord.ui.button(label="◀", style=discord.ButtonStyle.secondary)
    async def previous_skin(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id == self.user_id:
            self.page = (self.page - 1) % len(skinList)
        await self.show(interaction)

    @discord.ui.button(label="Purchase", style=discord.ButtonStyle.success)
    async def purchase(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.user_id:
            await self.show(interaction)
            return
        skin = skinList[self.page]
        # only if they have enough Boondollars and don't own it yet (checked by MongoDB in the same step, so pressing twice can't buy it twice)
        bought = inventory_collection.update_one(
            {"user_id": self.user_id, "boondollars": {"$gte": skin["price"]}, "skins": {"$ne": skin_id(skin)}},
            {"$inc": {"boondollars": -skin["price"]}, "$push": {"skins": skin_id(skin)}})
        if bought.modified_count:
            note = f"\n\n🛍️ Bought **{skin_title(skin)}**! Put it on with **/skin equip**."
        else:
            have = (inventory_collection.find_one({"user_id": self.user_id}) or {}).get("boondollars", 0)
            note = f"\n\n❌ You need **{skin['price'] - have}** more Boondollars for this one." if have < skin["price"] else ""
        await self.show(interaction, note)

    @discord.ui.button(label="▶", style=discord.ButtonStyle.secondary)
    async def next_skin(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id == self.user_id:
            self.page = (self.page + 1) % len(skinList)
        await self.show(interaction)

    async def on_timeout(self):
        for child in self.children:
            child.disabled = True
        if self.shop_interaction:
            try:
                await self.shop_interaction.edit_original_response(view=self)
            except discord.HTTPException:
                pass


@shop_group.command(name="premium")
async def shop_premium(interaction: discord.Interaction):
    """Buy skins for your characters with Boondollars"""
    if not inventory_collection.find_one({"user_id": interaction.user.id}):
        await interaction.response.send_message(f"{interaction.user.mention} No inventory data found. Please contact an Admin immediately.", ephemeral=True)
        return
    if not skinList:
        await interaction.response.send_message("There are no skins for sale right now.", ephemeral=True)
        return
    view = SkinShopView(interaction.user.id)
    embed, files = view.page_message()
    await interaction.response.send_message(embed=embed, files=files, view=view, ephemeral=True)
    view.shop_interaction = interaction


bot.tree.add_command(shop_group)
skin_group = app_commands.Group(name="skin", description="Put the skins you bought on your characters")


async def skin_type_autocomplete(interaction: discord.Interaction, current: str):
    """type in /skin equip: the cards of the character picked in char that have skins."""
    typed = current.strip().lower()
    cards = character_groups.get(interaction.namespace.char, all_characters)
    return [app_commands.Choice(name=characterTitles[card], value=card) for card in cards
            if any(skin["char"] == card for skin in skinList) and typed in characterTitles[card].lower()][:25]


async def skin_name_autocomplete(interaction: discord.Interaction, current: str):
    """skin in /skin equip: the skins of the card picked in type (the player's own first), and Default to take it off."""
    user_data = inventory_collection.find_one({"user_id": interaction.user.id}) or {}
    card = find_character(getattr(interaction.namespace, "type", None) or "")
    owned, on = set(user_data.get("skins") or []), equipped_skins(user_data)
    typed = current.strip().lower()
    choices = []
    for skin in sorted((skin for skin in skinList if skin["char"] == card), key=lambda skin: skin_id(skin) not in owned):
        if typed in skin["name"].lower():
            note = " (on)" if on.get(card) is skin else "" if skin_id(skin) in owned else f" (not bought, {skin['price']} Boondollars)"
            choices.append(app_commands.Choice(name=skin["name"] + note, value=skin["name"]))
    if typed in "default (no skin)":
        choices.append(app_commands.Choice(name="Default (no skin)", value="default"))
    return choices[:25]


@skin_group.command(name="equip")
@app_commands.rename(char_type="type")
@app_commands.describe(char="Which character", char_type="Which of their cards", skin="Which skin (Default takes it off)")
@app_commands.choices(char=character_group_choices)
@app_commands.autocomplete(char_type=skin_type_autocomplete, skin=skin_name_autocomplete)
async def skin_equip(interaction: discord.Interaction, char: app_commands.Choice[str], char_type: str, skin: str):
    """Put a skin you bought on one of your characters (it shows in your battles)"""
    user_data = inventory_collection.find_one({"user_id": interaction.user.id})
    if not user_data:
        await interaction.response.send_message(f"{interaction.user.mention} No inventory data found. Please contact an Admin immediately.", ephemeral=True)
        return
    shown = lambda text: discord.utils.escape_mentions(discord.utils.escape_markdown(text.strip()[:100]))
    card = next((card for card in character_groups[char.value] if char_type.strip().lower() in (card, characterTitles[card].lower())), None)
    if not card:
        await interaction.response.send_message(f"**{shown(char_type)}** is not one of **{char.name}'s** cards! Pick one from the **type** menu.", ephemeral=True)
        return
    if skin.strip().lower() in ("default", "default (no skin)"):
        inventory_collection.update_one({"user_id": interaction.user.id}, {"$unset": {f"equipped_skins.{card}": ""}})
        await interaction.response.send_message(f"**{characterTitles[card]}** is back to their normal look.", ephemeral=True)
        return
    skins = [option for option in skinList if option["char"] == card]
    chosen = next((option for option in skins if option["name"].lower() == skin.strip().lower()), None)
    if not chosen:
        names = ", ".join(f"**{option['name']}**" for option in skins)
        await interaction.response.send_message(f"**{characterTitles[card]}** has no skin called **{shown(skin)}**. "
                                                + (f"Their skins: {names}" if names else "They don't have any skins."), ephemeral=True)
        return
    if skin_id(chosen) not in (user_data.get("skins") or []):
        await interaction.response.send_message(f"You don't own **{skin_title(chosen)}** yet. Buy it in **/shop premium** for {chosen['price']} Boondollars.", ephemeral=True)
        return
    inventory_collection.update_one({"user_id": interaction.user.id}, {"$set": {f"equipped_skins.{card}": chosen["name"]}})
    await interaction.response.send_message(f"**{characterTitles[card]}** is wearing **{chosen['name']}** now. You'll see it in your battles.", ephemeral=True)


bot.tree.add_command(skin_group)


# ============================================================================
# /achievements (achievementList in utils.py, achievement_helper.py checks them when every battle ends)
# ============================================================================
class AchievementPages(discord.ui.View):
    """The pages of /achievements, the Next Page button goes to the next one (and back to the first after the last)."""

    def __init__(self, user_id, user_data):
        super().__init__(timeout=600)
        self.user_id, self.user_data, self.page = user_id, user_data, 0
        self.pages = achievement_helper.pages(user_data)
        self.next_page.disabled = len(self.pages) < 2

    def embed(self):
        have = len(set(self.user_data.get("achievements") or []) & set(achievement_helper.ACHIEVEMENTS))
        embed = discord.Embed(title=f"🏆 Achievements ({have}/{len(achievementList)})", description=self.pages[self.page], color=0x3f48cc)
        embed.set_footer(text=f"Page {self.page + 1}/{len(self.pages)} • Boondollars: {self.user_data.get('boondollars', 0)}")
        return embed

    @discord.ui.button(label="Next Page ▶", style=discord.ButtonStyle.primary)
    async def next_page(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.user_id:
            await interaction.response.send_message("These aren't your achievements! Use /achievements to see yours.", ephemeral=True)
            return
        self.page = (self.page + 1) % len(self.pages)
        await interaction.response.edit_message(embed=self.embed(), view=self)


@bot.tree.command(name="achievements")
async def achievements_command(interaction: discord.Interaction):
    """See every achievement, the ones you have, their rewards and your Boondollars"""
    user_data = inventory_collection.find_one({"user_id": interaction.user.id})
    if not user_data:
        await interaction.response.send_message(f"{interaction.user.mention} No inventory data found. Please contact an Admin immediately.")
        return
    view = AchievementPages(interaction.user.id, user_data)
    await interaction.response.send_message(embed=view.embed(), view=view)


# ============================================================================
# /index: the bestiary (indexEntries in utils.py)
# ============================================================================
def index_sources(entry):
    """stats_from of an /index entry as a list: 1 enemy, an enemyGroups fight, or a list of enemies (the Archagents)."""
    sources = entry.get("stats_from") or []
    return [sources] if isinstance(sources, str) else list(sources)


for index_category, index_list in indexEntries.items():
    for index_name, index_entry in index_list.items():
        if not os.path.exists(index_entry["image"]):
            print(f"[INDEX WARNING] The picture of {index_name} in /index ({index_entry['image']}) doesn't exist, so it shows without one.")
        for source in index_sources(index_entry):
            if source not in enemyAttributes and source not in enemyGroups:
                print(f"[INDEX WARNING] {index_name} in /index has {source!r} in stats_from, but there's no enemy called that.")


def index_stats(entry):
    """The Stats text of an /index entry: the real battle stats of its enemies (1 line each), or the ones typed in utils.py."""
    enemies = [enemy for source in index_sources(entry) for enemy in enemyGroups.get(source, {}).get("enemies", [source]) if enemy in enemyAttributes]
    if enemies:
        lines = []
        for enemy in enemies:
            hp, attack, defense, _, evasion, accuracy = enemyAttributes[enemy][:6]
            stats = f"HP {hp} · ATK {attack} · DEF {defense} · ACC {accuracy} · EVA {evasion}"
            lines.append(f"**{enemy}**: {stats}" if len(enemies) > 1 else stats)
        return "\n".join(lines)
    return " · ".join(f"{stat} {'?' if value is None else value}" for stat, value in (entry.get("stats") or {}).items()) or "?"


async def index_entry_autocomplete(interaction: discord.Interaction, current: str):
    """The entries in the category already picked in /index (all of them if none is picked yet)."""
    category = interaction.namespace.category
    typed = current.strip().lower().replace("’", "'")
    return [app_commands.Choice(name=name, value=name) for group, entries in indexEntries.items() if category in (group, None) or category not in indexEntries
            for name in entries if typed in name.lower()][:25]


@bot.tree.command(name="index")
@app_commands.describe(category="Which kind of enemy", entry="Which one to look at")
@app_commands.choices(category=[app_commands.Choice(name=name, value=name) for name in indexEntries])
@app_commands.autocomplete(entry=index_entry_autocomplete)
async def index_command(interaction: discord.Interaction, category: app_commands.Choice[str], entry: str):
    """Look up an enemy: its stats, a description and its picture"""
    entries = indexEntries[category.value]
    name = next((name for name in entries if name.lower() == entry.strip().lower().replace("’", "'")), None)
    if name is None:
        typed = discord.utils.escape_mentions(discord.utils.escape_markdown(entry.strip()[:100]))
        await interaction.response.send_message(f"There is no **{typed}** in **{category.name}**. Pick one of these: "
                                                + ", ".join(f"**{name}**" for name in entries), ephemeral=True)
        return
    info = entries[name]
    embed = discord.Embed(title=name, color=0x3f48cc)
    embed.add_field(name="Stats", value=index_stats(info), inline=False)  # stats first, then the description
    embed.add_field(name="Description", value=info.get("description") or "No description yet.", inline=False)
    embed.set_footer(text=category.name)
    if os.path.exists(info["image"]):
        filename = os.path.basename(info["image"])
        embed.set_image(url=f"attachment://{filename}")  # attached, so a .gif plays
        await interaction.response.send_message(embed=embed, file=discord.File(info["image"], filename=filename))
    else:
        await interaction.response.send_message(embed=embed)


# ============================================================================
# /profile view and /profile edit
# ============================================================================
# Saved on the player: "fought" (how many times they started a /battle against each enemy, like {"Jack Noir": 3}), "emblems" (the
# ids of the achievement emblems they have, from achievementEmblems in utils.py, given by hand in MongoDB for now) and "profile"
# (what /profile edit changed: "favorite" = a dev name, "hidden_emblems" = emblem ids they hid, "hide_most_fought" = true when hidden)

profile_group = app_commands.Group(name="profile", description="Your profile: team, favorite character, most fought enemies and emblems")
EMBLEMS_PER_ROW = 3
for emblem_id, emblem in achievementEmblems.items():
    if not os.path.exists(emblem["image"]):
        print(f"[EMBLEM WARNING] The picture of the {emblem_id} emblem ({emblem['image']}) doesn't exist, so /profile can't show it.")


def player_emblems(user_data):
    """The emblem ids a player has, in the order of achievementEmblems (ids that aren't in it are left out)."""
    owned = user_data.get("emblems") or []
    for emblem_id in owned:
        if emblem_id not in achievementEmblems:
            print(f"[EMBLEM WARNING] Player {user_data.get('user_id')} has an emblem called {emblem_id!r}, but achievementEmblems in utils.py doesn't have it.")
    return [emblem_id for emblem_id in achievementEmblems if emblem_id in owned]


def emblem_picture(emblem_ids):
    """The emblems at the size they were made, EMBLEMS_PER_ROW in a row, as 1 PNG for the bottom of /profile view (None if there are none)."""
    pictures = [Image.open(achievementEmblems[e]["image"]).convert("RGBA") for e in emblem_ids if os.path.exists(achievementEmblems[e]["image"])]
    if not pictures:
        return None
    gap, width, height = 10, max(p.width for p in pictures), max(p.height for p in pictures)
    columns, rows = min(EMBLEMS_PER_ROW, len(pictures)), -(-len(pictures) // EMBLEMS_PER_ROW)
    sheet = Image.new("RGBA", (columns * (width + gap) + gap, rows * (height + gap) + gap), (*pictureBackground, 255))  # grey (utils.py)
    for n, picture in enumerate(pictures):
        sheet.paste(picture, (gap + (n % EMBLEMS_PER_ROW) * (width + gap), gap + (n // EMBLEMS_PER_ROW) * (height + gap)), picture)
    buffer = io.BytesIO()
    sheet.save(buffer, "PNG")
    buffer.seek(0)
    return buffer


@profile_group.command(name="view")
async def profile_view(interaction: discord.Interaction):
    """Show your profile: your team, favorite character, most fought enemies and emblems"""
    user_data = inventory_collection.find_one({"user_id": interaction.user.id})
    if not user_data:
        await interaction.response.send_message(f"{interaction.user.mention} No inventory data found. Please contact an Admin immediately.")
        return
    settings = user_data.get("profile") or {}
    embed = discord.Embed(color=0x3f48cc)
    embed.set_author(name=interaction.user.name)                  # their Discord username, top left
    embed.set_thumbnail(url=interaction.user.display_avatar.url)  # their profile picture, top right

    team = user_data.get("team", [])
    embed.add_field(name="Team", value="\n".join(f"**{n}.** {characterTitles.get(team[n - 1], team[n - 1]) if n <= len(team) else 'Empty'}"
                                                 for n in range(1, 5)), inline=False)
    favorite = settings.get("favorite")
    embed.add_field(name="Favorite Character", value=characterTitles.get(favorite, favorite) if favorite else "None yet (pick one with **/profile edit**)", inline=False)
    if not settings.get("hide_most_fought"):
        fought = sorted((user_data.get("fought") or {}).items(), key=lambda pair: -pair[1])[:3]
        embed.add_field(name="Most Fought Enemies", value="\n".join(f"**{n}.** {enemy}: {count} time{'' if count == 1 else 's'}"
                                                                    for n, (enemy, count) in enumerate(fought, start=1)) or "No battles yet", inline=False)

    # the emblems at the bottom, as their own pictures (all of them unless they hid some with /profile edit)
    owned = player_emblems(user_data)
    shown = [e for e in owned if e not in settings.get("hidden_emblems", [])]
    picture = emblem_picture(shown)
    if shown:
        embed.add_field(name="Emblems", value=" • ".join(achievementEmblems[e]["name"] for e in shown), inline=False)
    elif not owned:
        embed.add_field(name="Emblems", value="None yet", inline=False)
    if picture:
        embed.set_image(url="attachment://emblems.png")
        await interaction.response.send_message(embed=embed, file=discord.File(picture, filename="emblems.png"))
    else:
        await interaction.response.send_message(embed=embed)


async def profile_emblem_autocomplete(interaction: discord.Interaction, current: str):
    """emblem in /profile edit: the emblems the player has, with whether they are shown right now."""
    user_data = inventory_collection.find_one({"user_id": interaction.user.id}) or {}
    hidden = (user_data.get("profile") or {}).get("hidden_emblems", [])
    typed = current.strip().lower()
    return [app_commands.Choice(name=f"{achievementEmblems[e]['name']} ({'hidden' if e in hidden else 'shown'})", value=e)
            for e in player_emblems(user_data) if typed in achievementEmblems[e]["name"].lower()][:25]


@profile_group.command(name="edit")
@app_commands.describe(favorite_char="Your favorite character", favorite_type="Which of their cards goes on your profile",
                       emblem="One of your emblems to show or hide", emblem_shown="True shows it, False hides it (leave it empty to switch it)",
                       show_most_fought="Show your most fought enemies on your profile")
@app_commands.choices(favorite_char=character_group_choices)
@app_commands.autocomplete(favorite_type=card_autocomplete("favorite_char"), emblem=profile_emblem_autocomplete)
async def profile_edit(interaction: discord.Interaction, favorite_char: app_commands.Choice[str] = None, favorite_type: str = None,
                       emblem: str = None, emblem_shown: bool = None, show_most_fought: bool = None):
    """Change your profile: favorite character, which emblems are shown and your most fought enemies"""
    user_data = inventory_collection.find_one({"user_id": interaction.user.id})
    if not user_data:
        await interaction.response.send_message(f"{interaction.user.mention} No inventory data found. Please contact an Admin immediately.", ephemeral=True)
        return
    settings = user_data.get("profile") or {}
    shown_text = lambda text: discord.utils.escape_mentions(discord.utils.escape_markdown(text.strip()[:100]))
    changes, done = {}, []

    # the favorite: a character and their card, like /team (it has to be one they own)
    if favorite_char or favorite_type:
        if not favorite_type:
            await interaction.response.send_message(f"Pick which of **{favorite_char.name}'s** cards in **favorite_type**.", ephemeral=True)
            return
        cards = character_groups[favorite_char.value] if favorite_char else all_characters
        char = next((card for card in cards if favorite_type.strip().lower() in (card, characterTitles[card].lower())), None)
        if not char:
            problem = f"**{shown_text(favorite_type)}** is not one of **{favorite_char.name}'s** cards!" if favorite_char else f"There's no character called **{shown_text(favorite_type)}**."
            await interaction.response.send_message(f"{problem} Pick one from the **favorite_type** menu.", ephemeral=True)
            return
        if user_data.get("inventory", {}).get(char, 0) < 1:
            await interaction.response.send_message(f"You don't own **{characterTitles[char]}**, your favorite has to be one of your characters.", ephemeral=True)
            return
        changes["profile.favorite"] = char
        done.append(f"Favorite character: **{characterTitles[char]}**")

    # 1 emblem at a time: shown or hidden (emblems are all shown until they hide them)
    if emblem or emblem_shown is not None:
        owned = player_emblems(user_data)
        picked = next((e for e in owned if emblem and emblem.strip().lower() in (e, achievementEmblems[e]["name"].lower())), None)
        if not picked:
            have = ", ".join(f"**{achievementEmblems[e]['name']}**" for e in owned) or "none yet"
            ask = f"You don't have an emblem called **{shown_text(emblem)}**." if emblem else "Pick which emblem in **emblem**."
            await interaction.response.send_message(f"{ask} Your emblems: {have}", ephemeral=True)
            return
        hidden = [e for e in settings.get("hidden_emblems", []) if e != picked]
        show = (picked in settings.get("hidden_emblems", [])) if emblem_shown is None else emblem_shown
        changes["profile.hidden_emblems"] = hidden if show else hidden + [picked]
        done.append(f"**{achievementEmblems[picked]['name']}** emblem: {'shown' if show else 'hidden'}")

    if show_most_fought is not None:
        changes["profile.hide_most_fought"] = not show_most_fought
        done.append(f"Most fought enemies: {'shown' if show_most_fought else 'hidden'}")

    if not changes:
        favorite = settings.get("favorite")
        owned = player_emblems(user_data)
        emblem_lines = ", ".join(f"{achievementEmblems[e]['name']} ({'hidden' if e in settings.get('hidden_emblems', []) else 'shown'})" for e in owned)
        await interaction.response.send_message(
            "Your profile settings:\n"
            f"Favorite character: **{characterTitles.get(favorite, favorite) if favorite else 'none yet'}**\n"
            f"Emblems: {emblem_lines or 'none yet'}\n"
            f"Most fought enemies: {'hidden' if settings.get('hide_most_fought') else 'shown'}\n"
            "Change them with the options of **/profile edit** (favorite_char + favorite_type, emblem + emblem_shown, show_most_fought).", ephemeral=True)
        return
    inventory_collection.update_one({"user_id": interaction.user.id}, {"$set": changes})
    await interaction.response.send_message("Profile updated!\n" + "\n".join(done) + "\nSee it with **/profile view**.", ephemeral=True)


bot.tree.add_command(profile_group)


HELP_GIF_URL = "https://media.discordapp.net/attachments/796742546910871562/1442307872490000432/JITSTUCKMOBILEGAME.gif?ex=6926efa1&is=69259e21&hm=160f8b3552a36078f4941e02aafbb3408a95be77be4f5ffa6697ff3aacd53397&format=webp&animated=true"
@bot.tree.command(name="help")
async def help_command(ctx):
    """Show Help"""
    await ctx.response.send_message(HELP_GIF_URL)

@bot.command()
async def syncapp(ctx: commands.Context) -> None:
    """Sync app commands to Discord."""
    await ctx.bot.tree.sync()
    await ctx.send('Application commands synchronized!')



if __name__ == "__main__":
    bot.run(TOKEN)