import logging
import os
import sys
from threading import Thread

import discord
from discord.ext import commands
from dotenv import load_dotenv
from flask import Flask

# .envファイルがある場合は環境変数を読み込む
load_dotenv()

# ログ出力の基本設定
logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

# --- Render対策: Flaskサーバーを裏で動かす ---
app = Flask(__name__)


@app.route("/")
def home():
    """Renderのヘルスチェック用エンドポイント"""
    return "Nyarisa Bot is alive! ✨"


def run_flask():
    """Flaskサーバーを起動する"""
    port = int(os.getenv("PORT", 8080))
    # 別スレッドから起動するためリローダーは無効化する
    app.run(host="0.0.0.0", port=port, use_reloader=False)


class NyarisaBot(commands.Bot):
    """Nyarisa Bot 本体クラス"""

    def __init__(self):
        # 不要なPrivileged Intentsによる起動失敗を防ぐため、必要なインテントのみ有効化する
        intents = discord.Intents.default()
        intents.message_content = True
        super().__init__(command_prefix="!", intents=intents)

    async def setup_hook(self):
        """起動時の初期設定（Cog読み込みとスラッシュコマンド同期）"""
        await self.load_extension("cogs.ai")
        logger.info("✅ cogs.ai を読み込みました")

        # スラッシュコマンドの同期処理
        try:
            guild_id_str = os.getenv("GUILD_ID", "").strip()
            if guild_id_str:
                guild_id = int(guild_id_str)
                guild = discord.Object(id=guild_id)
                self.tree.copy_global_to(guild=guild)
                synced = await self.tree.sync(guild=guild)
                logger.info(
                    "🔄 ギルド(%s)へスラッシュコマンドを同期しました: %s",
                    guild_id,
                    [cmd.name for cmd in synced],
                )
            else:
                synced = await self.tree.sync()
                logger.info(
                    "🔄 グローバルへスラッシュコマンドを同期しました: %s",
                    [cmd.name for cmd in synced],
                )
        except ValueError:
            logger.error("⚠️ GUILD_ID の値が数値ではないため、グローバル同期に切り替えます")
            try:
                synced = await self.tree.sync()
                logger.info(
                    "🔄 グローバルへスラッシュコマンドを同期しました: %s",
                    [cmd.name for cmd in synced],
                )
            except Exception as exc:
                logger.error("❌ スラッシュコマンドの同期に失敗しました: %s", exc, exc_info=exc)
        except Exception as exc:
            logger.error("❌ スラッシュコマンドの同期に失敗しました: %s", exc, exc_info=exc)

    async def on_ready(self):
        """Discord接続完了時のイベント"""
        if self.user:
            logger.info(
                "💖 %s (ID: %s) がログインしたわよ！ | 参加サーバー数: %d | message_content=%s",
                self.user.name,
                self.user.id,
                len(self.guilds),
                self.intents.message_content,
            )

    async def on_command_error(self, ctx: commands.Context, error: commands.CommandError):
        """プレフィックス・ハイブリッドコマンドの共通エラーハンドラ"""
        # 存在しないコマンド名は無視する
        if isinstance(error, commands.CommandNotFound):
            return

        message: str | None = None
        original = getattr(error, "original", error)

        if isinstance(error, commands.MissingPermissions):
            message = "🚫 このコマンドを使うにはサーバーの管理者権限が必要よ！"
        elif isinstance(error, commands.NoPrivateMessage):
            message = "🏠 このコマンドはサーバー内のチャンネルでのみ使えるわ！"
        elif isinstance(error, commands.MissingRequiredArgument):
            message = f"😵 必要な引数が足りないみたい！ (`{error.param.name}`)"
        elif isinstance(original, discord.Forbidden):
            logger.error(
                "🚫 権限不足(discord.Forbidden)でコマンド '%s' の応答送信に失敗しました (Channel ID: %s): %s",
                ctx.command,
                getattr(ctx.channel, "id", "unknown"),
                original,
            )
            message = "🚫 Botにこのチャンネルでのメッセージ送信または埋め込みリンクの権限が足りないみたい！"
        else:
            logger.error(
                "❌ コマンド '%s' の実行中にエラーが発生しました",
                ctx.command,
                exc_info=error,
            )
            message = "💥 コマンドの実行中にエラーが起きちゃったみたい。時間をおいてもう一度試してね！"

        if message:
            try:
                await ctx.send(message)
            except (discord.Forbidden, discord.HTTPException) as send_exc:
                logger.warning("⚠️ エラーメッセージの送信にも失敗しました: %s", send_exc)


bot = NyarisaBot()

if __name__ == "__main__":
    token = os.getenv("DISCORD_BOT_TOKEN")
    if not token:
        logger.error("❌ 環境変数 DISCORD_BOT_TOKEN が設定されていません。")
        sys.exit(1)

    # Flaskを別スレッドで起動（Render対策）
    flask_thread = Thread(target=run_flask, daemon=True)
    flask_thread.start()

    # ボットの起動
    try:
        bot.run(token)
    except discord.errors.PrivilegedIntentsRequired:
        logger.error(
            "❌ PrivilegedIntentsRequired: Discord Developer Portal の Bot 設定画面で "
            "「Message Content Intent」を ON にしてください。"
        )
        sys.exit(1)
