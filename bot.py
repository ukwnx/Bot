import discord
from discord.ext import commands
from discord import app_commands
import os
import random
import sqlite3
import aiohttp
from datetime import datetime, date
from flask import Flask
from threading import Thread

# --- INVISIBLE WEB SERVER FOR RENDER FREE TIER ---
app = Flask('')

@app.route('/')
def home():
    return "Bot is alive and running!"

def run_web_server():
    # Render automatically uses port 10000 on its free tier plans
    port = int(os.environ.get("PORT", 10000))
    app.run(host='0.0.0.0', port=port)

def keep_alive():
    t = Thread(target=run_web_server)
    t.start()

# --- CONFIGURATION (YOUR CHANNELS INTEGRATED) ---
TOKEN = os.getenv("DISCORD_TOKEN", "YOUR_BOT_TOKEN_HERE")
GENERATE_CHANNEL_ID = 1535081652890378370  # Your #generate Channel ID
STOCK_CHANNEL_ID = 1522291620886741234     # Your #restock Channel ID
STOCK_MESSAGE_ID_FILE = "stock_msg_id.txt" 

TIER_CONFIG = {
    "free": {
        "file": "free.txt", 
        "limit": 2, 
        "role_name": "@everyone", 
        "link": "https://work.ink"
    },
    "premium": {"file": "premium.txt", "limit": 5, "role_name": "Premium Member"},
    "vip": {"file": "vip.txt", "limit": 10, "role_name": "VIP Member"}
}

intents = discord.Intents.all()

class AccountBot(commands.Bot):
    def __init__(self):
        super().__init__(command_prefix="!", intents=intents)
        
    async def setup_hook(self):
        self.conn = sqlite3.connect("bot_data.db")
        self.cursor = self.conn.cursor()
        self.cursor.execute("""
            CREATE TABLE IF NOT EXISTS claims (
                user_id INTEGER, tier TEXT, claim_date TEXT, claim_count INTEGER,
                PRIMARY KEY (user_id, tier, claim_date)
            )
        """)
        self.conn.commit()
        await self.tree.sync()
        print("Slash commands globally synced successfully!")

bot = AccountBot()

# --- UTILITIES ---
def get_daily_claims(user_id, tier):
    today = str(date.today())
    bot.cursor.execute("SELECT claim_count FROM claims WHERE user_id = ? AND tier = ? AND claim_date = ?", (user_id, tier, today))
    row = bot.cursor.fetchone()
    return row if row else 0

def increment_daily_claims(user_id, tier):
    today = str(date.today())
    current = get_daily_claims(user_id, tier)
    if current == 0:
        bot.cursor.execute("INSERT INTO claims VALUES (?, ?, ?, 1)", (user_id, tier, today))
    else:
        bot.cursor.execute("UPDATE claims SET claim_count = ? WHERE user_id = ? AND tier = ? AND claim_date = ?", (current + 1, user_id, tier, today))
    bot.conn.commit()

def count_lines(file_path):
    if not os.path.exists(file_path): return 0
    with open(file_path, "r", encoding="utf-8") as f:
        return len([line for line in f if line.strip()])

async def update_stock_channel():
    channel = bot.get_channel(STOCK_CHANNEL_ID)
    if not channel: return

    embed = discord.Embed(title="📦 LIVE ACCOUNT STOCK STATUS", color=discord.Color.purple(), timestamp=datetime.utcnow())
    embed.description = "Updates automatically in real-time when stock levels change."
    
    for tier_name, config in TIER_CONFIG.items():
        count = count_lines(config["file"])
        embed.add_field(
            name=f"✨ {tier_name.upper()} TIER",
            value=f"• **Stock:** `{count}` available\n• **Daily Limit:** `{config['limit']}` per user\n• **Access:** {'Everyone' if config['role_name'] == '@everyone' else config['role_name']}",
            inline=False
        )
    
    msg_id = None
    if os.path.exists(STOCK_MESSAGE_ID_FILE):
        with open(STOCK_MESSAGE_ID_FILE, "r") as f:
            try: msg_id = int(f.read().strip())
            except ValueError: pass

    if msg_id:
        try:
            msg = await channel.fetch_message(msg_id)
            await msg.edit(embed=embed)
            return
        except discord.NotFound: pass

    new_msg = await channel.send(embed=embed)
    with open(STOCK_MESSAGE_ID_FILE, "w") as f: f.write(str(new_msg.id))

# --- LIVE WORK.INK SYSTEM VERIFICATION ---
async def verify_workink_key(key: str) -> bool:
    base_address = "https://work" + ".ink/api/public/v1/keys/verify"
    url = f"{base_address}?key={key}"
    async with aiohttp.ClientSession() as session:
        try:
            async with session.get(url) as response:
                if response.status == 200:
                    data = await response.json()
                    return data.get("valid", False)
        except Exception:
            return False
    return False


# --- SLASH COMMANDS ---
@bot.tree.command(name="generate", description="Request a stock verification route.")
@app_commands.describe(tier="The stock distribution tier level")
@app_commands.choices(tier=[
    app_commands.Choice(name="Free Tier (Work.ink Link)", value="free"),
    app_commands.Choice(name="Premium Tier (Instant)", value="premium"),
    app_commands.Choice(name="VIP Tier (Instant)", value="vip")
])
async def generate(interaction: discord.Interaction, tier: app_commands.Choice[str]):
    if interaction.channel_id != GENERATE_CHANNEL_ID:
        await interaction.response.send_message(f"❌ Please use this command in <#{GENERATE_CHANNEL_ID}>.", ephemeral=True)
        return

    tier_key = tier.value
    config = TIER_CONFIG[tier_key]
    
    if config["role_name"] != "@everyone":
        has_role = any(role.name.lower() == config["role_name"].lower() for role in interaction.user.roles)
        if not has_role:
            await interaction.response.send_message(f"❌ Missing required **{config['role_name']}** role properties.", ephemeral=True)
            return

    current_claims = get_daily_claims(interaction.user.id, tier_key)
    if current_claims >= config["limit"]:
        await interaction.response.send_message(f"❌ Daily cap met! Max `{config['limit']}` uses daily for this tier pool.", ephemeral=True)
        return

    if tier_key == "free":
        increment_daily_claims(interaction.user.id, tier_key)
        await interaction.response.send_message(
            f"🔗 **Free Verification Endpoint Gateway**\n"
            f"Navigate through the gateway link below to fetch your security access string, then apply `/claim`.\n\n"
            f"👉 **Link:** <{config['link']}>\n"
            f"Daily requests logged: `{current_claims + 1}/{config['limit']}`", 
            ephemeral=True
        )
        return

    file_name = config["file"]
    if not os.path.exists(file_name) or count_lines(file_name) == 0:
        await interaction.response.send_message(f"❌ Out of stock for the **{tier_key.upper()}** allocation tier!", ephemeral=True)
        return

    await interaction.response.defer(ephemeral=True)

    with open(file_name, "r", encoding="utf-8") as f:
        lines = [line.strip() for line in f if line.strip()]

    selected_account = random.choice(lines)
    lines.remove(selected_account)

    with open(file_name, "w", encoding="utf-8") as f:
        for line in lines: f.write(line + "\n")

    increment_daily_claims(interaction.user.id, tier_key)
    await update_stock_channel()
    await interaction.followup.send(f"🔑 **Your {tier_key.upper()} Account Credentials:**\n```\n{selected_account}\n```")

@bot.tree.command(name="claim", description="Process your system key verification string.")
@app_commands.describe(key="The system unlock verification token")
async def claim_key(interaction: discord.Interaction, key: str):
    if interaction.channel_id != GENERATE_CHANNEL_ID:
        await interaction.response.send_message(f"❌ Use this command inside <#{GENERATE_CHANNEL_ID}>.", ephemeral=True)
        return

    await interaction.response.defer(ephemeral=True)

    is_valid = await verify_workink_key(key.strip())
    if not is_valid:
        await interaction.followup.send("❌ Fraudulent or expired key verification token parsed! Recreate your gateway path.")
        return

    file_name = TIER_CONFIG["free"]["file"]
    if not os.path.exists(file_name) or count_lines(file_name) == 0:
        await interaction.followup.send("❌ Key authenticated, but free system stock pools are completely drained! Contact Admin.")
        return

    with open(file_name, "r", encoding="utf-8") as f:
        lines = [line.strip() for line in f if line.strip()]

    selected_account = random.choice(lines)
    lines.remove(selected_account)

    with open(file_name, "w", encoding="utf-8") as f:
        for line in lines: f.write(line + "\n")

    await update_stock_channel()
    await interaction.followup.send(f"🔓 **Key Authenticated! Account Credentials Issued:**\n```\n{selected_account}\n```")

# --- TEXT CHANNEL PREFIX COMMAND FOR RESTOCK ---
@bot.command(name="restock")
async def restock_command(ctx, tier: str):
    if not ctx.author.guild_permissions.administrator:
        await ctx.send("❌ You do not have permissions to restock.")
        return

    tier_key = tier.lower().strip()
    if tier_key not in TIER_CONFIG:
        await ctx.send("❌ Use `free`, `premium`, or `vip` designations.")
        return

    if not ctx.message.attachments:
        await ctx.send("❌ Attach a valid file dataset collection.")
        return

    attachment = ctx.message.attachments
    file_bytes = await attachment.read()
    new_lines = [line.strip() for line in file_bytes.decode("utf-8").splitlines() if line.strip()]

    with open(TIER_CONFIG[tier_key]["file"], "a", encoding="utf-8") as f:
        for line in new_lines: f.write(line + "\n")

    await ctx.send(f"✅ Appended **{len(new_lines)}** accounts to the `{tier_key}` system.")
    await update_stock_channel()

@bot.event
async def on_ready():
    print(f"Bot logged in as {bot.user}")
    await update_stock_channel()

# --- BOOT PROTOCOLS ---
if __name__ == "__main__":
    keep_alive()  # Launches the invisible web routing portal
    bot.run(TOKEN)
