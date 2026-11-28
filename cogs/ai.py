import asyncio
import logging
import os
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands, tasks
from google import genai
from google.genai import types
from openai import AsyncOpenAI

logger = logging.getLogger(__name__)

# --- 設定エリア ---
CONFIG_FILE = "auto_channel.txt"
TARGET_MENTION_ID = os.getenv("TARGET_MENTION_ID", "1575088909606715392")
API_TIMEOUT_SECONDS = 30.0
DISCORD_MESSAGE_LIMIT = 2000

# 9段階・全社ハイブリッド・リレーリスト
# 形式: (プロバイダー種別, モデル名, APIキー環境変数名, base_url)
MODELS_PRIORITY = [
    ("google", "gemini-4-hydrogen", "GOOGLE_API_KEY", None),  # 1. [Google]
    ("openai", "openai/gpt-oss-120b", "GROQ_API_KEY", "https://api.groq.com/openai/v1"),  # 2. [Groq]
    ("openai", "gpt-oss-120b", "CEREBRAS_API_KEY", "https://api.cerebras.ai/v1"),  # 3. [Cerebras]
    ("google", "gemini-3.8-flash", "GOOGLE_API_KEY", None),  # 4. [Google]
    ("openai", "qwen/qwen3.8-27b", "GROQ_API_KEY", "https://api.groq.com/openai/v1"),  # 5. [Groq]
    ("openai", "qwen-3.8-27b", "CEREBRAS_API_KEY", "https://api.cerebras.ai/v1"),  # 6. [Cerebras]
    ("openai", "openrouter/free", "OPENROUTER_API_KEY", "https://openrouter.ai/api/v1"),  # 7. [OpenRouter]
    ("google", "gemini-3.5-flash-lite", "GOOGLE_API_KEY", None),  # 8. [Google]
    ("openai", "openai/gpt-oss-20b", "GROQ_API_KEY", "https://api.groq.com/openai/v1"),  # 9. [Groq]
]


def split_message(text: str, limit: int = DISCORD_MESSAGE_LIMIT) -> list[str]:
    """Discordの文字数上限に合わせてテキストを安全に分割する。"""
    if not text:
        return []
    if len(text) <= limit:
        return [text]

    chunks: list[str] = []
    remaining = text
    while remaining:
        if len(remaining) <= limit:
            chunks.append(remaining)
            break

        # 改行位置を優先して分割し、文章が途中でぶつ切りになりにくくする
        split_idx = remaining.rfind("\n", 0, limit)
        if split_idx != -1:
            split_idx += 1
        else:
            split_idx = limit

        chunks.append(remaining[:split_idx])
        remaining = remaining[split_idx:]
    return chunks


class AI(commands.Cog):
    """AI応答および定期雑談機能を提供するCog"""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.auto_channel_id = self.load_channel_id()
        self.last_used_model: Optional[str] = None
        self.auto_message_loop.start()

    async def cog_unload(self):
        """Cogアンロード時に定期ループを停止する"""
        self.auto_message_loop.cancel()

    def load_channel_id(self) -> Optional[int]:
        """設定ファイルまたは環境変数から自動送信チャンネルIDを読み込む"""
        if os.path.exists(CONFIG_FILE):
            try:
                with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                    raw_value = f.read().strip()
                if raw_value:
                    return int(raw_value)
            except (OSError, ValueError) as exc:
                logger.warning("⚠️ %s の読み込みに失敗しました: %s", CONFIG_FILE, exc)

        # Render再起動時にファイルが消えた場合に備えて環境変数も参照する
        env_channel_id = os.getenv("AUTO_CHANNEL_ID", "").strip()
        if env_channel_id:
            try:
                return int(env_channel_id)
            except ValueError:
                logger.warning("⚠️ 環境変数 AUTO_CHANNEL_ID の値が不正です: %s", env_channel_id)
        return None

    def save_channel_id(self, channel_id: int):
        """自動送信チャンネルIDを設定ファイルへ保存する"""
        try:
            with open(CONFIG_FILE, "w", encoding="utf-8") as f:
                f.write(str(channel_id))
        except OSError as exc:
            logger.error("❌ %s への書き込みに失敗しました: %s", CONFIG_FILE, exc)

    def get_api_key(self, key_name: str) -> Optional[str]:
        """指定された環境変数からAPIキーを取得する（Google系はGEMINI_API_KEYもフォールバック参照）"""
        api_key = os.getenv(key_name)
        if not api_key and key_name == "GOOGLE_API_KEY":
            api_key = os.getenv("GEMINI_API_KEY")
        return api_key.strip() if api_key else None

    @tasks.loop(hours=1)
    async def auto_message_loop(self):
        """1時間おきの自動送信ループ"""
        if not self.auto_channel_id:
            return

        channel = self.bot.get_channel(self.auto_channel_id)
        if not channel:
            try:
                channel = await self.bot.fetch_channel(self.auto_channel_id)
            except Exception as exc:
                logger.warning("⚠️ 自動送信チャンネル(%s)の取得に失敗しました: %s", self.auto_channel_id, exc)
                return

        prompt = (
            f"<@{TARGET_MENTION_ID}> あれ？過疎ってきてない？？？"
            "みんなでワイワイ雑談して盛り上げよう！宣伝も忘れずに！"
        )
        try:
            response = await self.get_smart_response(prompt)
            if response:
                full_text = f"<@{TARGET_MENTION_ID}> {response}"
                for chunk in split_message(full_text, limit=DISCORD_MESSAGE_LIMIT):
                    await channel.send(chunk)
        except Exception as exc:
            logger.error("❌ 自動送信ループ内でエラーが発生しました: %s", exc, exc_info=exc)

    @auto_message_loop.before_loop
    async def before_auto_message_loop(self):
        """Botの準備が完了するまで自動送信ループの開始を待機する"""
        await self.bot.wait_until_ready()

    async def get_smart_response(
        self,
        prompt: str,
        system_prompt: str = "あなたは超フレンドリーなAIです。",
    ) -> Optional[str]:
        """
        【司令塔】9つのAIを順番に試し、エラーが出たら即座に次のAIへ交代する。
        すべてのプロバイダーを非同期＋タイムアウト付きで呼び出す。
        """
        for p_type, model_name, key_name, base_url in MODELS_PRIORITY:
            api_key = self.get_api_key(key_name)
            if not api_key:
                logger.info("⚠️ %s のAPIキー(%s)が見当たらないわ！次に行くわよ！", model_name, key_name)
                continue

            try:
                if p_type == "google":
                    # --- Google AI Studio (新SDK: google-genai) ---
                    client = genai.Client(
                        api_key=api_key,
                        http_options=types.HttpOptions(timeout=int(API_TIMEOUT_SECONDS * 1000)),
                    )
                    try:
                        response = await asyncio.wait_for(
                            client.aio.models.generate_content(
                                model=model_name,
                                contents=prompt,
                                config=types.GenerateContentConfig(
                                    system_instruction=system_prompt
                                ),
                            ),
                            timeout=API_TIMEOUT_SECONDS + 5,
                        )
                    finally:
                        if hasattr(client.aio, "aclose"):
                            await client.aio.aclose()

                    text = (getattr(response, "text", None) or "").strip()
                    if text:
                        self.last_used_model = model_name
                        return text
                    raise ValueError("空のレスポンスが返されました")

                else:
                    # --- OpenAI互換 (Groq, Cerebras, OpenRouter) ---
                    extra_headers = None
                    if base_url and "openrouter.ai" in base_url:
                        extra_headers = {
                            "HTTP-Referer": "https://github.com/nyarisa-bot",
                            "X-Title": "NyarisaBot",
                        }

                    async with AsyncOpenAI(
                        base_url=base_url,
                        api_key=api_key,
                        timeout=API_TIMEOUT_SECONDS,
                    ) as client:
                        create_kwargs = {
                            "model": model_name,
                            "messages": [
                                {"role": "system", "content": system_prompt},
                                {"role": "user", "content": prompt},
                            ],
                        }
                        if extra_headers:
                            create_kwargs["extra_headers"] = extra_headers

                        response = await asyncio.wait_for(
                            client.chat.completions.create(**create_kwargs),
                            timeout=API_TIMEOUT_SECONDS + 5,
                        )

                    content = (response.choices[0].message.content or "").strip()
                    if content:
                        self.last_used_model = model_name
                        return content
                    raise ValueError("空のレスポンスが返されました")

            except Exception as exc:
                # エラー（制限、タイムアウト、モデルが見つからない等）が出たら、次のモデルへ交代
                logger.warning("⚠️ %s がダメだったわ！次へいくわよ！: %s", model_name, exc)
                continue

        return None

    @commands.hybrid_command(
        name="ask",
        aliases=["ai"],
        description="AIに質問します",
    )
    @app_commands.describe(question="AIに聞きたい質問内容")
    async def ask(self, ctx: commands.Context, *, question: Optional[str] = None):
        """AIに質問して回答を返す（!ask / /ask 両対応）"""
        if not question or not question.strip():
            await ctx.send("😵 質問がないとパニックになっちゃう！")
            return

        # スラッシュコマンドは3秒以内に応答が必要なため defer() で待機状態を伝える
        if ctx.interaction is not None:
            await ctx.defer()
            answer = await self.get_smart_response(question)
        else:
            async with ctx.typing():
                answer = await self.get_smart_response(question)

        if answer:
            for chunk in split_message(f"🧠 {answer}", limit=DISCORD_MESSAGE_LIMIT):
                await ctx.send(chunk)
        else:
            # 全ての9つのAIがダメだった場合
            await ctx.send(
                "😱 **にゃー！にゃりさが全滅したぁぁ！！ 💥**\n"
                "全てのAIが制限かエラーで動けないみたい。`/status`（または `!status`）でAPIキー設定も確認してみてね！💦"
            )

    @commands.hybrid_command(
        name="set_auto",
        description="1時間おきの自動送信チャンネルをこのチャンネルに設定します",
    )
    @commands.guild_only()
    @commands.has_permissions(administrator=True)
    @app_commands.default_permissions(administrator=True)
    async def set_auto(self, ctx: commands.Context):
        """現在のチャンネルを自動送信先として保存する（!set_auto / /set_auto 両対応）"""
        self.auto_channel_id = ctx.channel.id
        self.save_channel_id(ctx.channel.id)
        await ctx.send(
            f"✅ 自動送信チャンネルを <#{ctx.channel.id}> に設定したわよ！✨\n"
            f"（Render再起動後も維持したい場合は、環境変数 `AUTO_CHANNEL_ID={ctx.channel.id}` も設定しておいてね）"
        )

    @commands.hybrid_command(
        name="status",
        description="Botの稼働状況やAPIキー設定・権限の診断情報を表示します",
    )
    async def status(self, ctx: commands.Context):
        """Botのステータスと診断情報を表示する（!status / /status 両対応）"""
        strategy_text = "9-Step Automatic Fallback"
        if self.last_used_model:
            strategy_text += f"\n(直近の成功モデル: `{self.last_used_model}`)"

        auto_channel_text = (
            f"<#{self.auto_channel_id}>" if self.auto_channel_id else "未設定"
        )

        # APIキーの設定状況（キー本体は絶対に出力しない）
        api_status_lines = [
            f"Google (`GOOGLE_API_KEY` / `GEMINI_API_KEY`): {'✅ 設定済み' if self.get_api_key('GOOGLE_API_KEY') else '❌ 未設定'}",
            f"Groq (`GROQ_API_KEY`): {'✅ 設定済み' if self.get_api_key('GROQ_API_KEY') else '❌ 未設定'}",
            f"Cerebras (`CEREBRAS_API_KEY`): {'✅ 設定済み' if self.get_api_key('CEREBRAS_API_KEY') else '❌ 未設定'}",
            f"OpenRouter (`OPENROUTER_API_KEY`): {'✅ 設定済み' if self.get_api_key('OPENROUTER_API_KEY') else '❌ 未設定'}",
        ]
        api_status_text = "\n".join(api_status_lines)

        # チャンネル権限の診断
        can_embed = True
        perm_text = "DM（権限チェック対象外）"
        if ctx.guild is not None and isinstance(ctx.channel, discord.abc.GuildChannel):
            me = ctx.guild.me or (
                ctx.guild.get_member(self.bot.user.id) if self.bot.user else None
            )
            if me is not None:
                perms = ctx.channel.permissions_for(me)
                can_embed = perms.embed_links
                perm_text = "\n".join(
                    [
                        f"チャンネルを見る: {'✅' if perms.view_channel else '❌'}",
                        f"メッセージを送信: {'✅' if perms.send_messages else '❌'}",
                        f"埋め込みリンク: {'✅' if perms.embed_links else '❌'}",
                    ]
                )
            else:
                perm_text = "権限情報を取得できませんでした"

        plain_text = (
            "💖 **Nyarisa Hybrid Status** 💖\n"
            f"**AI Strategy:** {strategy_text}\n"
            "**Commands:** プレフィックス (`!`) / スラッシュ (`/`) 両対応\n"
            f"**Auto Channel:** {auto_channel_text}\n\n"
            f"**API Keys:**\n{api_status_text}\n\n"
            f"**Channel Permissions:**\n{perm_text}"
        )

        if can_embed:
            embed = discord.Embed(
                title="💖 Nyarisa Hybrid Status 💖",
                color=discord.Color.purple(),
            )
            embed.add_field(name="AI Strategy", value=strategy_text, inline=False)
            embed.add_field(
                name="Commands",
                value="プレフィックス (`!`) / スラッシュ (`/`) 両対応",
                inline=True,
            )
            embed.add_field(name="Auto Channel", value=auto_channel_text, inline=True)
            embed.add_field(name="API Keys", value=api_status_text, inline=False)
            embed.add_field(name="Channel Permissions", value=perm_text, inline=False)
            try:
                await ctx.send(embed=embed)
                return
            except discord.Forbidden:
                logger.warning("⚠️ Embed送信権限がないためテキスト形式で送信します")

        await ctx.send(plain_text)


async def setup(bot: commands.Bot):
    """CogをBotに登録する"""
    await bot.add_cog(AI(bot))
# ai.py の一番最後にこれを追加するんだにゃ！
async def setup(bot):
    await bot.add_cog(AI(bot))
