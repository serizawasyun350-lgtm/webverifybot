import os
import requests
from flask import Flask, request, redirect
from threading import Thread

app = Flask(__name__)

# Bot本体と共有するデータ（本番環境ではSQLiteやPostgreSQL等のDB推奨）
# auth_tokens: { user_token: {"user_id": int, "guild_id": int, "role_id": int} }
auth_tokens = {}
# guild_configs: { guild_id: {"base_url": str, "role_id": int, "link": str, "redirect_uri": str} }
guild_configs = {}

# Botのイベントループとロール付与関数をmain.pyから受け取るための変数
bot_instance = None
assign_role_callback = None

CLIENT_ID = os.getenv("CLIENT_ID")
CLIENT_SECRET = os.getenv("CLIENT_SECRET")

@app.route('/')
def home():
    return "Bot is alive!"

# 1. /verify?token={usertoken} へのアクセス処理
@app.route('/verify')
def verify():
    token = request.args.get('token')
    if not token or token not in auth_tokens:
        return "<h3>エラー: 無効または期限切れの認証トークンです。</h3>", 400

    data = auth_tokens[token]
    guild_id = data["guild_id"]
    config = guild_configs.get(guild_id, {})
    
    # /setupwebauth でカスタムリンクが設定されている場合はそちらへ飛ばす場合、
    # もしくはDiscord OAuth2認証へリダイレクトさせる場合
    redirect_uri = config.get("redirect_uri")
    if redirect_uri and CLIENT_ID:
        # stateパラメータにusertokenを入れてDiscord OAuth2画面へ誘導
        oauth_url = (
            f"https://discord.com/api/oauth2/authorize"
            f"?client_id={CLIENT_ID}"
            f"&redirect_uri={requests.utils.quote(redirect_uri, safe='')}"
            f"&response_type=code"
            f"&scope=identify"
            f"&state={token}"
        )
        return redirect(oauth_url)
    else:
        # OAuth2を使わずトークンアクセスのみで即認証完了させる場合
        if bot_instance and assign_role_callback:
            bot_instance.loop.create_task(
                assign_role_callback(guild_id, data["user_id"], data["role_id"])
            )
            del auth_tokens[token]
            return "<h3>認証が完了しました！Discordに戻ってロールが付与されているか確認してください。</h3>"
        return "<h3>システムエラー: Botが準備できていません。</h3>", 500

# 2. Discord OAuth2 からのリダイレクトURL受け取り処理（例: /callback）
@app.route('/callback')
def callback():
    code = request.args.get('code')
    state_token = request.args.get('state')  # /verify で渡した usertoken

    if not code or not state_token or state_token not in auth_tokens:
        return "<h3>認証エラー: 不正なリクエストか、セッションが切れています。</h3>", 400

    data = auth_tokens[state_token]
    guild_id = data["guild_id"]
    config = guild_configs.get(guild_id, {})
    redirect_uri = config.get("redirect_uri")

    # 認可コードをアクセストークンに交換
    token_res = requests.post(
        "https://discord.com/api/oauth2/token",
        data={
            "client_id": CLIENT_ID,
            "client_secret": CLIENT_SECRET,
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
        },
        headers={"Content-Type": "application/x-www-form-urlencoded"}
    )

    if token_res.status_code != 200:
        return f"<h3>OAuth2トークン取得失敗</h3><p>{token_res.text}</p>", 400

    access_token = token_res.json().get("access_token")

    # ユーザー情報を取得して本人確認
    user_res = requests.get(
        "https://discord.com/api/users/@me",
        headers={"Authorization": f"Bearer {access_token}"}
    )
    if user_res.status_code != 200:
        return "<h3>ユーザー情報の取得に失敗しました。</h3>", 400

    oauth_user_id = int(user_res.json().get("id"))
    if oauth_user_id != data["user_id"]:
        return "<h3>エラー: ボタンを押したDiscordアカウントと、ブラウザでログインしているアカウントが一致しません。</h3>", 403

    # ロール付与タスクをDiscord Bot側で実行
    if bot_instance and assign_role_callback:
        bot_instance.loop.create_task(
            assign_role_callback(guild_id, data["user_id"], data["role_id"])
        )
        del auth_tokens[state_token]
        return "<h3>Web認証が完了しました！Discordに戻ってください。</h3>"

    return "<h3>エラー: Botが応答しませんでした。</h3>", 500

def run():
    # Renderが指定するPORT環境変数を使用（デフォルトは8080）
    port = int(os.environ.get("PORT", 8080))
    app.run(host="0.0.0.0", port=port)

def keep_alive(bot, callback_func):
    global bot_instance, assign_role_callback
    bot_instance = bot
    assign_role_callback = callback_func
    t = Thread(target=run)
    t.daemon = True
    t.start()
