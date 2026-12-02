import os
import requests
from flask import Flask, request, redirect
from threading import Thread

app = Flask(__name__)

# データ保存用の辞書
auth_tokens = {}   # { user_token: {"user_id": int, "guild_id": int, "role_id": int} }
guild_configs = {} # { guild_id: {"base_url": str, "role_id": int, "link": str, "redirect_uri": str} }

bot_instance = None
assign_role_callback = None

CLIENT_ID = os.getenv("CLIENT_ID")
CLIENT_SECRET = os.getenv("CLIENT_SECRET")

@app.route('/')
def home():
    return "Bot is alive and running!"

# 1. /verify?token={usertoken} の処理
@app.route('/verify', methods=['GET'])
def verify():
    token = request.args.get('token')
    print(f"[DEBUG] /verify アクセス検知 - token: {token}")
    
    if not token or token not in auth_tokens:
        return "<h3>エラー: 無効または期限切れの認証トークンです。Discordから再度ボタンを押し直してください。</h3>", 400

    data = auth_tokens[token]
    guild_id = data["guild_id"]
    config = guild_configs.get(guild_id, {})
    
    redirect_uri = config.get("redirect_uri")
    
    # リダイレクトURL（Discord OAuth2）が設定されている場合はそちらへ飛ばす
    if redirect_uri and CLIENT_ID:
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
        # OAuthを使わない場合は直接ロールを付与
        if bot_instance and assign_role_callback:
            bot_instance.loop.create_task(
                assign_role_callback(guild_id, data["user_id"], data["role_id"])
            )
            del auth_tokens[token]
            return "<h3>認証が完了しました！Discordに戻ってロールが付与されているか確認してください。</h3>"
        return "<h3>システムエラー: Botが準備できていません。</h3>", 500

# 2. Discord認証からのリダイレクト受け取り処理（/callback）
@app.route('/callback', methods=['GET'])
def callback():
    code = request.args.get('code')
    state_token = request.args.get('state')
    print(f"[DEBUG] /callback アクセス検知 - code: {bool(code)}, state: {state_token}")

    if not code or not state_token or state_token not in auth_tokens:
        return "<h3>認証エラー: 不正なリクエストか、セッションが切れました。</h3>", 400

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

    # ユーザー情報取得
    user_res = requests.get(
        "https://discord.com/api/users/@me",
        headers={"Authorization": f"Bearer {access_token}"}
    )
    if user_res.status_code != 200:
        return "<h3>ユーザー情報の取得に失敗しました。</h3>", 400

    oauth_user_id = int(user_res.json().get("id"))
    if oauth_user_id != data["user_id"]:
        return "<h3>エラー: ボタンを押したアカウントとブラウザのアカウントが一致しません。</h3>", 403

    # ロール付与
    if bot_instance and assign_role_callback:
        bot_instance.loop.create_task(
            assign_role_callback(guild_id, data["user_id"], data["role_id"])
        )
        del auth_tokens[state_token]
        return "<h3>Web認証が完了しました！Discordに戻ってください。</h3>"

    return "<h3>エラー: Botが応答しませんでした。</h3>", 500

def run():
    port = int(os.environ.get("PORT", 8080))
    app.run(host="0.0.0.0", port=port)

def keep_alive(bot, callback_func):
    global bot_instance, assign_role_callback
    bot_instance = bot
    assign_role_callback = callback_func
    t = Thread(target=run)
    t.daemon = True
    t.start()
