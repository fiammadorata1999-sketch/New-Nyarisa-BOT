import discord
from discord.ext import commands
from flask import Flask
import threading
import os
from dotenv import load_dotenv

# 環境変数の読み込み
load_dotenv()

# Flaskの設定（Renderの生存確認用）
app = Flask(__name__)

@app.route('/')
def hello():
    return "Nyarisa is alive! 💖", 200

def run_flask():
    port = int(os.environ.get("PORT", 8080))
    app.run(host='0.0.0.0', port=port)

class NyarisaBot(commands.Bot):
    def __init__(self):
        # メッセージの内容を読み取るための設定（これがないと反応しないにゃ！）
        intents = discord.Intents.default()
        intents.message_content = True 
        intents.members = True
        
        super().__init__(command_prefix='!', intents=intents)

    async def setup_hook(self):
        # 【超重要】cogsフォルダの中のai.pyを読み込む設定だにゃ！
        try:
            await self.load_extension('cogs.ai')
            print("💖 にゃりさ、AI機能の準備完了だにゃ！")
        except Exception as e:
            print(f"😱 にゃー！AIの読み込みに失敗したにゃ！: {e}")

    async def on_ready(self):
        print(f'💖 {self.user.name} がオンラインになったにゃ！')
        
        # スラッシュコマンドを同期する（これで / コマンドが使えるようになるにゃ！）
        try:
            await self.tree.sync()
            print("✅ スラッシュコマンドを同期したにゃ！")
        except Exception as e:
            print(f"😱 にゃー！コマンドの同期に失敗したにゃ！: {e}")

    async def on_message(self, message):
        if message.author == self.user:
            return
        await self.process_commands(message)

if __name__ == "__main__":
    # Flaskをバックグラウンドで起動
    threading.Thread(target=run_flask, daemon=True).start()

    # Discord Botの起動
    bot = NyarisaBot()
    TOKEN = os.getenv('DISCORD_BOT_TOKEN')

    if TOKEN:
        try:
            bot.run(TOKEN)
        except Exception as e:
            print(f"😱 にゃー！起動に失敗したにゃ！: {e}")
    else:
        print("😱 にゃー！DISCORD_BOT_TOKEN が設定されてないにゃ！")
