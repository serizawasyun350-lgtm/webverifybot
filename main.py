import os
import secrets
import discord
from discord import app_commands
from discord.ext import commands
import keep_alive

TOKEN = os.getenv("DISCORD_TOKEN")

intents = discord.Intents.default()
intents.members = True  # ロール付与に必要

class AuthBot(commands.Bot):
    def __init__(self):
        super().__init__(command_prefix="/", intents=intents)

    async def setup_hook(self):
        # 永続的なビュー（再起動後もボタンが動くようにする）
        self.add_view(VerifyButtonView())
        await self.tree.sync()

bot = AuthBot()

# Flask側から呼び出されるロール付与関数
async def assign_role(guild_id: int, user_id: int, role_id: int):
    guild = bot.get_guild(guild_id)
    if not guild:
        return
    member = guild.get_member(user_id)
    if not member:
        try:
            member = await guild.fetch_member(user_id)
        except discord.NotFound:
            return
    role = guild.get_role(role_id)
    if role and member:
        await member.add_roles(role, reason="Web認証完了")

# 認証パネルのボタンUI
class VerifyButtonView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Web認証を開始する", style=discord.ButtonStyle.green, custom_id="web_verify_start_btn")
    async def verify_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild_id = interaction.guild_id
        config = keep_alive.guild_configs.get(guild_id)

        if not config or "base_url" not in config or "role_id" not in config:
            await interaction.response.send_message(
                "⚠️ サーバーの認証設定が完了していません。管理者に `/setup2` と `/setupwebauth` の実行を依頼してください。",
                ephemeral=True
            )
            return

        # ユーザー固有のワンタイムトークンを生成
        user_token = secrets.token_urlsafe(24)
        keep_alive.auth_tokens[user_token] = {
            "user_id": interaction.user.id,
            "guild_id": guild_id,
            "role_id": config["role_id"]
        }

        base_url = config["base_url"].rstrip("/")
        verify_url = f"{base_url}/verify?token={user_token}"

        embed = discord.Embed(
            title="🔐 Web認証リンクを発行しました",
            description=f"以下のリンクから認証を完了してください。\n\n👉 **[認証ページを開く]({verify_url})**\n\n※このリンクはあなた専用です。他人に共有しないでください。",
            color=discord.Color.blue()
        )
        if config.get("link"):
            embed.add_field(name="関連リンク", value=config["link"], inline=False)

        await interaction.response.send_message(embed=embed, ephemeral=True)

# コマンド1: /setup2 {guildid} {baseurl}
@bot.tree.command(name="setup2", description="サーバーIDとベースURL（RenderのURL）を設定します")
@app_commands.describe(
    guildid="設定対象のサーバーID",
    baseurl="RenderのURL（例: https://your-app.onrender.com）"
)
@app_commands.default_permissions(administrator=True)
async def setup2(interaction: discord.Interaction, guildid: str, baseurl: str):
    try:
        g_id = int(guildid)
    except ValueError:
        await interaction.response.send_message("❌ `guildid` は数字で入力してください。", ephemeral=True)
        return

    if g_id not in keep_alive.guild_configs:
        keep_alive.guild_configs[g_id] = {}

    keep_alive.guild_configs[g_id]["base_url"] = baseurl.rstrip("/")

    await interaction.response.send_message(
        f"✅ **基本設定を保存しました**\n・サーバーID: `{g_id}`\n・Base URL: `{baseurl.rstrip('/')}`",
        ephemeral=True
    )

# コマンド2: /setupwebauth {role} {link} {リダイレクトurl}
@bot.tree.command(name="setupwebauth", description="認証ロール・案内リンク・リダイレクトURLを設定し認証パネルを設置します")
@app_commands.describe(
    role="認証完了後に付与するロール",
    link="案内用URL（不要な場合は 'なし' 等）",
    redirect_url="Discord Developer Portalに登録したリダイレクトURL（例: https://your-app.onrender.com/callback）"
)
@app_commands.default_permissions(administrator=True)
async def setupwebauth(interaction: discord.Interaction, role: discord.Role, link: str, redirect_url: str):
    g_id = interaction.guild_id
    if g_id not in keep_alive.guild_configs:
        keep_alive.guild_configs[g_id] = {}

    keep_alive.guild_configs[g_id]["role_id"] = role.id
    keep_alive.guild_configs[g_id]["link"] = link
    keep_alive.guild_configs[g_id]["redirect_uri"] = redirect_url

    embed = discord.Embed(
        title="🛡️ Web認証パネル",
        description="下のボタンを押して専用URLを発行し、Web認証を行ってください。",
        color=discord.Color.green()
    )
    if link.startswith("http"):
        embed.add_field(name="詳細・規約リンク", value=link, inline=False)

    await interaction.response.send_message("✅ Web認証パネルを設置しました。", ephemeral=True)
    await interaction.channel.send(embed=embed, view=VerifyButtonView())

@bot.event
async def on_ready():
    print(f"Logged in as {bot.user} (ID: {bot.user.id})")

if __name__ == "__main__":
    # Flaskサーバー（keep_alive）を別スレッドで起動
    keep_alive.keep_alive(bot, assign_role)
    bot.run(TOKEN)
