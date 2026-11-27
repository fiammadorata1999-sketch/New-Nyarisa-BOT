import discord
from discord.ext import commands
from flask import Flask
import threading
import os
from dotenv import load_dotenv
from ai import AI  # ai.py から AI クグをインポート

# 環境変数の読み込み
load_dotenv()

# Discord Botの設定
TOKEN = os.getenv('DISCORD_BOT_TOKEN')
# サーバーIDがわかる場合は、ここに入れるとコマンドが爆速で反映されます
# 例: GUILD_ID = 123456789012345678
GUILD_ID = None 

class NyarisaBot(commands.Bot):
    def __init__(self):
        # メッセージの内容を読み取るために重要！
        intents = discord.Intents.default()
        intents.message_content = True 
        intents.members = True
        
        super().__init__(command_prefix='!', intents=intents)

    async def setup_hook(self):
        # Cog（ai.py）の読み込み
        await self.load_extension('cogs.ai')
        print("💖 にゃりさ、準備完了だにゃ！")

    async def on_ready(self):
        print(f'💖 {self.user.name} がオンラインになったにゃ！')
        
        # スラッシュコマンドをDiscordに同期する（これが重要！）
        print("🔄 コマンドを同期中...")
        if GUILD_ID:
            from discord import app_commands
            guild = discord.Object(id=GUILD_ID)
            self.tree.copy_global_to(guild=guild)
            await self.tree.sync(guild=guild)
            print(f"✅ サーバーID {GUILD_ID} にコマンドを同期したにゃ！")
        else:
            await self.tree.sync()
            print("✅ 全てのサーバーに向けてグローバルにコマンドを同期したにゃ！")

# Flaskの設定（Renderの生存確認用）
app = Flask(__name__)

@app.route('/')
def hello():
    return "Nyarisa is alive! 💖", 200

def run_flask():
    # Renderのポート設定に対応
    port = int(os.environ.get("PORT", 8080))
    app.run(host='0.0.0.0', port=port)

# メイン処理
if __name__0 == "__main__":
    # Flaskを別スレッドで起動
    threading.Thread(target=run_flask, daemon=True).start()

    # Discord Botの起動
    bot = NyarisaBot()
    
    # もしコマンドが動かない場合は、ここも追加してね
    @bot.event
    async def on_message(message):
        if message.author == bot.user:
            return
        # prefixコマンド（!コマンド）を使いたい場合はこれが必要
        await bot.process_commands(message)

    if TOKEN:
        try:
            bot.run(TOKEN)
        except Exception as e:
            print(f"😱 にゃー！起動に失敗したにゃ！: {e}")
    else:
        print("😱 にゃー！DISCORD_BOT_TOKEN が設定されてないにゃ！")

        sys.exit(1)
