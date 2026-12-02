# Jit Bot

**The ultimate Discord Jitstuck GACHA GAME experience!**

## Installation Requirements:
 - "**Visual Studio Code**": I suggest you get this because you can add your github account directly to the IDE and you can talk to the github copilot AI directly inside of the codespace and it'll automatically read the code (so you don't have to copy and paste into chatgpt or something else)
 - Python 3.14.0 or something similar works
 - Mongodb --> Currently it points to localhost
 - Make sure you get MongoDB compass as itll be easier to use (its the GUI version)

 That should be it however if there are any errors let me know

## How to Setup:

### Install the Zip
 - Click the green button that says code and install the zip of the repository
 - Unzip the repository into a location of your choosing
 - Create a new file called "token.env" it will be used later

### Setup Discord Bot
 - Watch any tutorial on youtube on how to setup a discord bot and going through Discord interface and adding to private server
 - **Note:** When you get the discord bot token add the token to the new file you made called "token.env" --> inside this file add the discord bot token like so:
 - DISCORD_TOKEN=[PLACE TOKEN HERE!]

### Setup MongoDB
 - Open MongoDB (Compass) and create a new database with the name of "jitstuck" and inside make a collection called: "inventory" --> on new users found it will auto generate everything required (hopefully)
 - The "items" collection gets made and filled with the starting items by itself the first time the bot starts

### Time to Run!:
 - You should be able to run the main.py file and it will be all good to go!
 - If python is not in your PATH you will have to force it when running main.py
 - Try this first: python3 main.py
 - If not then do something like:

  & C:/Users/Youruser/AppData/Local/Python/pythoncore-3.14-64/python.exe c:/Users/YourUser/jitbotlocation/main.py

## A Few Final Notes:
 - You can always run /syncapp which will reset everything and fix any weird synchronization issues. Dont forget to reload Discord [CTRL + R] after running this command as the client needs a refresh too!
 - All gifs pertaining to /char have to be taken from a web link so sadly can't be stored locally (it is possible but discord doesn't like it so unless an issue is ran into then they will stay like that) --> this means you can't view them without running the bot and running the command
 - Battle.py is where all the battle logic SHOULD go --> Main.py asks stuff of battle.py to do and it does all LOGIC
 - Utils.py is a beautiful simple python file that stores pure data and can be referenced from Battle.py or main.py
 - calculate_feet.py should be moved into its own folder called "tools" as its never run by the program and you would only run it yourself with specific parameters when adding a new character to figure out spacing
 - I suggest moving the final 3 pngs and gifs into folders to keep it clean and fixing the code when it points to them
 - If you want to enable sssr_max then go to main.py, find the line that starts with all_characters = (near the top, search for it with CTRL + F) and uncomment the + secretChar
 - Finally any changes you do to the bots code you must stop and restart the bot for them to truly apply

## Adding a new banner
Banners are what /roll rolls on and what /banner shows. They all live in one file called **banners.py**, and you don't need to know how to code to add one.

1. Stop the bot.
2. Open **banners.py**. The top of the file explains every field.
3. Find the block marked **TEMPLATE**. Copy everything from the `# add_banner(` line down to the `# )` line.
4. Paste it at the very bottom of the file.
5. Remove the `# ` from the start of every line you pasted. In VS Code you can select the lines and press **Ctrl + /** to do it all at once.
6. Fill it in:
   - **name**: what the banner is called in Discord. Every banner needs its own name.
   - **description**: a sentence or two about the banner.
   - **image** (optional): a web link starting with https://, or a picture inside the bot folder like `graphics/banner.gif`.
   - **color** (optional): a color code like `"#3f48cc"`.
   - **ssr_rate, sr_rate, r_rate** (and sssr_rate if you need it): the % chance of each rarity. They must add up to exactly 100.
   - **contents**: the characters that can be pulled, using the short names from the top of utils.py like `"r_trey"`. You don't type the rarity, the bot gets it from utils.py.
   - **featured** (optional): characters that get a star in /banner. It's only for show and doesn't change the chances.
7. Save the file and start the bot again.
8. Read the console. If something is wrong you'll see a **[BANNER WARNING]** line that names the banner and says what to fix, for example a misspelled character name or rates that don't add up to 100. The bot keeps running, it just leaves out what it can't use.
9. In Discord run **/banner** to check it, and **/roll** to roll on it.

Good to know:
 - Changing or adding banners only needs a **restart**. You only need **/syncapp** when a command itself changes, like the first time you run this version of the bot (because /banner is new and /roll changed). After a /syncapp remember to reload Discord with CTRL + R.
 - To change a banner edit its block. To remove a banner delete its block. Then restart.
 - All banners share the same rolls.
 - Adding a new character to utils.py doesn't put it on any banner by itself. Add it to a banner's contents too. The console warns you about any character that isn't on a banner.
 - Secret characters like sssr_max are left out of every banner until you turn them on (see A Few Final Notes above).
 - Ungettable characters (**ungettableChar** in utils.py, like ssr_hazi) are never on a banner, and the console doesn't warn about them. To give one to a player, add it to their **inventory** in Compass (like `ssr_hazi: 1`). To make one gettable, take it out of ungettableChar and add it to a banner.

## Items
Players buy items with **Grist** in **/item store**, put one in their team's item slot with **/item equip**, and check it with **/item show**. The equipped item helps the whole team in every battle. Every /item reply is only visible to the player who used the command.

| Item | Price | What it does |
|---|---|---|
| Agent Knife | 35 | +5% ATK and +10% EVA for every team member |
| Dersite Enforcer Hat | 250 | +10% max HP for every team member |
| Dersite Longman's Spear | 325 | +15% ATK and +15% ACC for the 3rd member of the team |
| Lucky Coin | 30 | Every hit your team lands has a 2% chance to be a critical hit for 1.5x damage |
| Perfectly Generic Object | 5 | +1 HP, +1 ATK, 1% less damage taken, +1% EVA and +1% ACC for every team member, only during the first 3 turns of each battle |
| Bag of Purina Treats | 45 | On turns 5, 10, 15 and so on, each team member heals 5% of their max HP |
| Dersite Knuckledusters | 275 | +20% damage for basic attacks (each character's first move) |
| Protein Brick | 75 | +50% ATK for every team member, but every turn there's a 50% chance the whole team hits themselves in the head with it and skips its turn |
| Knife Noir | Not sold | Every hit from a character's basic attack (their first move, like Punch or Dropkick) gives the enemy a stack of Bleed: 3% of its max HP at the end of the turn. An enemy can have at most 3 stacks at once. Has a 10% chance to drop when you beat Jack Noir |
| Noah's Larpometer | 65 | +10% Grist for every battle your team wins (rounded up), but nobody's HP can be seen during battles |
| Samsung Camera | 40 | The enemy team skips its first turn of each battle |
| Huawei Laptop | Not sold | Your whole team skips its first 3 turns of each battle, then gets +25% ATK, 25% less damage taken and +25% ACC for the rest of the battle. Has a 10% chance to drop when you beat Garry's Mod |
| Ultimate Weapon | Not sold | Adds an **Absorb** button to battles (explained below). Has a 20% chance to drop when you beat the Heroes of Legend (that fight is commented out right now, so it can't drop) |

How items work:
 - A player can own one of each item. Equipping doesn't use the item up, and swapping puts the old item back with their other items.
 - The item is locked in when a battle starts. Swapping items during a battle only counts from the next battle.
 - EVA and ACC bonuses are added onto the % chance, the same way ability buffs work. A "turn" is one full round of a battle.
 - Item bonuses only exist during battles. They are never saved onto the characters.
 - Items don't work in the Heroes of Legend fight (**noItems** in **enemyGroups**, utils.py). The Heroes also get the first turn there (**goesFirst**).
 - The Heroes of Legend fight is commented out in **battleCategories** (utils.py), so nobody can fight them right now. Everything about them is still there (**enemyGroups**, their stats and moves, the Ultimate Weapon), putting "Heroes of Legend" back in the Bosses list brings the fight back.

**The Ultimate Weapon** shows an **Absorb** button in battles while it is equipped. Absorb wins the fight on the spot, with the normal Grist, drops and boss wins, and every enemy that was still standing goes into the weapon. As long as they are in there, all enemies in that player's battles get their base ATK, DEF and EVA added on (no HP or ACC), even when the weapon isn't equipped. The weapon holds one fight's enemies at a time, so the button turns into **Release**. Release puts them into the current fight at full HP and takes their stats off the other enemies again. Winning that fight empties the weapon. Losing, retreating or timing out puts them back in. After a Release, Absorb works again from the next battle. What is in the weapon is saved as **absorbed** on the player's inventory document.

### Grist
Players earn Grist by **winning** a /battle. Losing, retreating or letting the battle time out gives nothing.

| Enemy | Grist for winning |
|---|---|
| Ruffian (1 shows up) | 5 |
| Ruffians (2 show up) | 7 |
| Spearman | 7 |
| Agent | 9 |
| Grunt | 15 |
| Teniente | 18 |
| Conquistador | 22 |
| Jack Noir | 35 |
| Draconian Dignitary | 35 |
| Courtyard Droll | 30 |
| Hegemonic Brute | 45 |
| Heroes of Legend (John, Rose, Dave and Jade, can't be fought right now) | 0 |
| Garry's Mod | 50 |

Players can spend Grist on items, or on rolls with the **Buy a Roll** button in /item store. A roll costs 15 Grist and they can buy as many as they like. To change the price, edit **rollPrice** in utils.py and restart the bot.
The **Buy 10 Rolls** button gives 10 rolls for 135 Grist, also as many times as they like. To change it, edit **rollBundleAmount** and **rollBundlePrice** in utils.py and restart the bot.

To change the battle amounts, edit **gristRewards** in utils.py (search for it with CTRL + F) and restart the bot. A new enemy needs a line there too, otherwise beating it gives 0 Grist and the console says so. It also has to be added to a category in **battleCategories** (utils.py), otherwise it doesn't show up in /battle.

**The Conquistador steals Grist** (Loot & Pillage): every party member that goes down while he is standing loots 10 Grist. Beating him gets all of it back on top of the reward. Losing, retreating or timing out loses it (a player can't go below 0 Grist). To change the amount or give it to another enemy, edit **enemyLoot** in utils.py.

There is no limit on Grist from battles: every win pays its full reward, bosses too, as many times as players like.

To give someone Grist by hand (for testing or as a reward), use MongoDB Compass:
1. Open the **jitstuck** database, then the **inventory** collection.
2. Type `{ "username": "theirname" }` in the filter box and press **Find**.
3. Hover over their document and click the pencil (**Edit Document**).
4. If they have no **grist** field yet, click the **+** next to the last field and add one called `grist`. Set its type to **Int32**, not String, then type the amount.
5. Click **Update**. It works straight away, without restarting the bot.

### Where items are saved
Everything about items is in MongoDB, in the **jitstuck** database:
 - The **items** collection has one document for every item: its name, price, description, picture and what it does.
 - Each player's document in the **inventory** collection has their **grist**, the **items** they own and their **equipped_item**.

The first time the bot starts with an empty **items** collection, it fills it with the starting items from the table above. After that you add and change items in MongoDB Compass, and you never need to touch the code. If you ever delete every item, the bot puts the starting items back on the next start.

### Adding a new item
1. Open MongoDB Compass, then the **jitstuck** database, then the **items** collection.
2. Click **ADD DATA**, then **Insert document**.
3. Delete what's in the box and paste this template:
   ```json
   {
     "name": "My New Item",
     "price": 25,
     "description": "Write a sentence or two about the item here.",
     "emoji": "🗡️",
     "image": "graphics/items/my_new_item.png",
     "effect": "stat_percent",
     "attack": 5,
     "defense": 5
   }
   ```
4. Change the values to what you want. The fields are explained below. Keep the quotes around text, and leave numbers without quotes.
5. Click **Insert**.
6. Restart the bot and read the console. If something is wrong you'll see an **[ITEM WARNING]** line that names the item and says what to fix, for example a price saved as text or a misspelled effect. The bot keeps running, it just leaves out what it can't use.
7. In Discord run **/item store** to check it. New items go at the end of the store.

To **change** an item, hover over its document in Compass, click the pencil, change the value, click **Update** and restart the bot. To **remove** one, click the bin icon on its document and restart.

**The fields:**
 - **name**: what the item is called in Discord. Every item needs its own name.
 - **price**: how much Grist it costs, a whole number above 0. Not needed when in_store is false.
 - **description**: a sentence or two shown in the store.
 - **emoji** (optional): an emoji shown next to the name.
 - **image** (optional): a web link starting with https://, or a picture inside the bot folder like `graphics/items/luckycoin.png`.
 - **effect**: what kind of thing it does, plus the numbers that effect needs:

| effect | What it does | Numbers it needs |
|---|---|---|
| `stat_percent` | The whole team gets a % bonus for the whole battle | any of `hp`, `attack`, `defense`, `evasion`, `accuracy` |
| `stat_flat` | The whole team gets a flat bonus for the whole battle | any of `hp`, `attack`, `defense`, `evasion`, `accuracy` |
| `temp_stat_flat` | Like stat_flat, but only for the first few turns of each battle | the stats, plus `turns` |
| `crit_chance` | Every hit the team lands has a chance to be a critical hit | `chance` (the %), `multiplier` (1.5 = 1.5x damage) |
| `periodic_heal` | Every few turns, everyone on the team heals a % of their max HP | `every` (5 = turns 5, 10, 15...), `percent` |
| `basic_attack_bleed` | Every hit from a basic attack (each character's first move) gives the enemy a stack of Bleed | `percent` (of the enemy's max HP), `turns`, optional `max_stacks` |
| `grist_bonus` | More Grist for every battle the team wins (rounded up) | `percent` |
| `skip_enemy_turns` | The enemy team skips its first few turns of each battle | `turns` |
| `delayed_stat_percent` | Like stat_percent, but it only starts after the first few turns and then lasts the rest of the battle | the stats, plus `turns` (3 = it starts on turn 4) |
| `basic_attack_damage` | Basic attacks (each character's first move) do that % more damage | `percent` |
| `absorb` | The Absorb / Release button, like the Ultimate Weapon | none |

 - What the stat numbers do: `hp` and `attack` are a % with stat_percent and a flat amount with stat_flat. `defense` always means the team takes that % less damage. `evasion` and `accuracy` are added onto the % chance to dodge or hit. The short names `atk`, `def`, `eva` and `acc` work too.
 - **in_store**, **drop_from** and **drop_chance** (optional): for an item that can't be bought and drops from an enemy instead, like Knife Noir. Use `"in_store": false`, the /battle enemy like `"drop_from": "Jack Noir"` and the % chance like `"drop_chance": 10`.
 - **skip_chance** and **skip_text** (optional): a downside like the Protein Brick has. skip_chance is the % chance every turn that the whole team skips its turn, and skip_text is what the battle log says when it happens.
 - **skip_turns** (optional): a downside like the Huawei Laptop has. The whole team always skips its first that many turns of each battle, like `"skip_turns": 3`. skip_text works with it too.
 - **team_slot** (optional, for the stat effects): only that member of the team gets the stats, like the Dersite Longman's Spear's `"team_slot": 3`.
 - **hide_hp** (optional): a downside like Noah's Larpometer has. With `"hide_hp": true` (Boolean in Compass) nobody's HP can be seen in the battle embed.
 - **max_stacks** (optional, for `basic_attack_bleed`): the most stacks of Bleed one enemy can have at once, like Knife Noir's `"max_stacks": 3`. Hits on an enemy that already has that many don't add another stack. Leave it out (or use 0) for no limit.

Good to know:
 - Adding or changing items needs a **restart** of the bot. You need **/syncapp** once, the first time you run this version of the bot, because /item is a new command. After a /syncapp remember to reload Discord with CTRL + R.
 - Numbers have to be saved as numbers. If Compass shows a number in quotes, its type is String: click the type next to the value and change it to **Int32** (or **Double** for numbers like 1.5).
 - Don't rename an item that people already own. Players' items are saved by name, so they would lose it.
 - A brand-new kind of effect (something none of the effects above can do) needs code in item_helper.py and battle.py first.
 - The store can show up to 23 items, because Discord allows 25 buttons and two of them are Buy a Roll and Buy 10 Rolls.

## Trading
**/trade** gives characters to another player, and can ask for some of theirs back:
 - **user**: who to trade with. **char** and **quantity**: the character you give and how many (the menu shows the characters you own).
 - **expect** and **expectquantity**: the character you want back and how many. Pick **None** in expect for a gift (expectquantity is left empty then). Leaving expectquantity empty asks for 1.
 - Example: `/trade user:Friend01 char:[Rewind] Abraize Masood quantity:1 expect:[Sworn Protectorate of Creation] Jayden Ceballos expectquantity:1`

The other player gets the request in a **DM** with a green **Yes** and a red **No** button (Discord only shows ephemeral messages to the person who used the command, so a DM is the private way to reach them). If their DMs are closed it goes in the channel instead, and only they can press the buttons. No changes the message to "The trade request was denied." Yes swaps the characters straight away. Both players' characters are checked again at that moment, so if either one doesn't have them anymore nothing is traded. A request expires after 10 minutes (**TRADE_TIMEOUT** in main.py), and the sender is told how it went. A character someone trades away completely also comes off their team.

## Index
**/index** shows an enemy's stats, a short description and its picture from graphics/bestiary. Players pick a **category** (Dersites, Underlings or Other) and then the **entry** in it.
 - Everything is in **indexEntries** in utils.py: the categories, the entries in each one (in the order the menu shows them), their picture, description and stats.
 - **stats_from** shows the real battle stats of that enemy (all 4 Heroes for Heroes of Legend), so they always match /battle. The Underlings have **stats** typed in instead, all **None** for now (shown as ?), and an empty description (shown as "No description yet."). Fill them in when they are ready.
 - A new entry needs its picture in graphics/bestiary (a .gif plays like the Heroes of Legend one). A new category also needs **/syncapp**; new entries only need a restart.
 - /index is new, so it needs **/syncapp** once (then CTRL + R in Discord).

## Profiles
**/profile view** shows a player's profile: their Discord username (top left), profile picture (top right), their team (slots 1 to 4), their favorite character, the 3 enemies they fought the most and their achievement emblems at the bottom. Discord needs a word after /profile, so viewing it is /profile view.

**/profile edit** changes it (only the player sees the reply). Every option is optional, using it without any shows their settings:
 - **favorite_char** + **favorite_type**: the favorite character, picked like in /team. It has to be a character they own.
 - **emblem** + **emblem_shown**: shows or hides one of their emblems (True shows it, False hides it, leaving emblem_shown empty switches it). Every emblem is shown until it is hidden.
 - **show_most_fought**: False hides the most fought enemies, True shows them again.

Good to know:
 - Every /battle a player starts counts as a fight against that enemy (wins, losses and retreats), saved in **fought** on their document in MongoDB. Fights from before /profile existed weren't counted.
 - The emblems are in **achievementEmblems** in utils.py (id, name and PNG in graphics/emblems). Nothing gives them out yet: to give one, add its id to an **emblems** list on the player's document in MongoDB (in Compass: add a field `emblems`, type Array, with for example `spanishgold` in it). A new emblem needs its PNG in graphics/emblems and a line in achievementEmblems.
 - What /profile edit changes is saved in **profile** on their document (**favorite**, **hidden_emblems**, **hide_most_fought**).
 - /profile is new, so it needs **/syncapp** once (then CTRL + R in Discord).

## Daily rewards
Players can use **/daily** once every 24 hours. Every claim moves them one day along a 7 day streak, and after day 7 it starts again at day 1. If more than 48 hours pass between two claims, the streak breaks and they go back to day 1. Every /daily reply is only visible to the player who used it.

| Day | Reward |
|---|---|
| 1, 2, 3 | 10 Grist each |
| 4, 5, 6 | 20 Grist each |
| 7 | **[S'all Good, Man] Noah Cave**, or 10 rolls if they already own him or already got him from /daily before |

Noah Cave can't be pulled from any banner, so /daily is the only way to get him, and every player can only get him from /daily once (even if they recycle him).

### Changing the rewards
1. Open **daily_rewards.py**. The top of the file explains everything a day can give.
2. Change the numbers, for example `4: {"grist": 25},`. Numbers have no quotes.
3. To change the waiting times, change **DAILY_COOLDOWN_HOURS** (24) or **STREAK_GRACE_HOURS** (48).
4. Save the file, restart the bot and read the console. Mistakes show up as a **[DAILY WARNING]** line that says what to fix.

Good to know:
 - Changing the rewards only needs a **restart**. You need **/syncapp** once, the first time you run this version of the bot, because /daily is a new command. After a /syncapp remember to reload Discord with CTRL + R.
 - Each player's document in MongoDB gets **last_daily** (when they last claimed, in UTC), **daily_streak** (the day they last claimed, 1 to 7) and **daily_got_sr_noah** (true once /daily gave them Noah Cave). Players without these fields have never claimed and can claim straight away.
 - A character used as a /daily reward is kept off every banner automatically. The console warns if banners.py lists it.