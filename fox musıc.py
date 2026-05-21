import tkinter as tk
from tkinter import messagebox, scrolledtext
import threading
import discord
from discord.ext import commands
from discord import app_commands, Embed
import yt_dlp
import asyncio
import json
import os
import time

# Ayarlar
CONFIG_FILE = "bot_config.json"

ytdlp_opts = {
    "format": "bestaudio[ext=webm]/bestaudio/best",
    "quiet": True,
    "default_search": "ytsearch",
    "noplaylist": True,
}

ffmpeg_opts = {
    "before_options": "-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5",
    "options": '-vn -af "alimiter=limit=0.9:release=50"',
}

intents = discord.Intents.default()
intents.message_content = True
intents.voice_states = True

bot = commands.Bot(command_prefix="!", intents=intents)

queues = {}
text_channels = {}
skip_lock = asyncio.Lock()
playing_status = {}

def load_token():
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                return json.load(f).get("token", "")
        except:
            return ""
    return ""

def save_token(token):
    try:
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump({"token": token}, f, ensure_ascii=False, indent=2)
    except:
        pass

def log(msg: str):
    log_box.config(state="normal")
    log_box.insert(tk.END, msg + "\n")
    log_box.see(tk.END)
    log_box.config(state="disabled")

def seconds_to_mmss(s):
    return f"{s//60}:{s%60:02d}"

def format_progress_bar(elapsed, total, length=15):
    filled = int(length * elapsed / total) if total else 0
    bar = "█" * filled + "─" * (length - filled)
    return bar

async def update_progress_message(guild_id):
    while True:
        if guild_id not in playing_status:
            break
        status = playing_status[guild_id]
        start = status["start_time"]
        duration = status["duration"]
        message = status["message"]
        title = status["title"]
        requester = status["requester"]
        extra_msg = status.get("extra_msg")

        elapsed = int(time.time() - start)
        if elapsed > duration:
            break

        bar = format_progress_bar(elapsed, duration)

        embed = Embed(title="🎶 ŞİMDİ ÇALIYOR", color=0x1DB954)
        embed.add_field(name="🎵 Şarkı", value=f"__{title}__", inline=False)
        embed.add_field(name="👤 İsteyen", value=requester, inline=True)
        embed.add_field(name="⏰ Süre", value=f"{seconds_to_mmss(elapsed)} / {seconds_to_mmss(duration)}", inline=True)
        embed.add_field(name="⏳ İlerleme", value=bar, inline=False)
        if extra_msg:
            embed.add_field(name="💬 Mesaj", value=extra_msg, inline=False)
        embed.set_footer(text="Ses kanalında çalıyor")

        try:
            await message.edit(embed=embed)
        except:
            pass

        await asyncio.sleep(5)

async def play_next(guild_id: int):
    guild = bot.get_guild(guild_id)
    if not guild:
        return
    vc = guild.voice_client
    if not vc or not vc.is_connected():
        return
    if guild_id not in queues or not queues[guild_id]:
        await vc.disconnect()
        log(f"[i] Kuyruk bitti → Ayrıldı ({guild_id})")
        if guild_id in playing_status:
            del playing_status[guild_id]
        return

    song = queues[guild_id].pop(0)
    query = song["query"]
    requester = song["requester"]
    extra_msg = song.get("extra_msg")

    try:
        with yt_dlp.YoutubeDL(ytdlp_opts) as ydl:
            info = ydl.extract_info(query, download=False)
            if "entries" in info:
                info = info["entries"][0]
            url = info["url"]
            title = info["title"]
            duration = info.get("duration", 0)
    except Exception as e:
        log(f"[X] {query} → {e}")
        await play_next(guild_id)
        return

    source = discord.FFmpegPCMAudio(url, **ffmpeg_opts)
    source = discord.PCMVolumeTransformer(source, volume=1.0)

    def after(error=None):
        if error:
            log(f"[X] Hata: {error}")
        fut = asyncio.run_coroutine_threadsafe(play_next(guild_id), bot.loop)
        try:
            fut.result()
        except:
            pass

    vc.play(source, after=after)
    log(f"[+] Çalıyor: {title} | İsteyen: {requester} | Süre: {seconds_to_mmss(duration)}")

    ch = text_channels.get(guild_id)
    if ch:
        try:
            embed = Embed(title="🎶 ŞİMDİ ÇALIYOR", color=0x1DB954)
            embed.add_field(name="🎵 Şarkı", value=f"__{title}__", inline=False)
            embed.add_field(name="👤 İsteyen", value=requester, inline=True)
            embed.add_field(name="⏰ Süre", value=f"0:00 / {seconds_to_mmss(duration)}", inline=True)
            embed.add_field(name="⏳ İlerleme", value="─" * 15, inline=False)
            if extra_msg:
                embed.add_field(name="💬 Mesaj", value=extra_msg, inline=False)
            embed.set_footer(text="Ses kanalında çalıyor")

            message = await ch.send(embed=embed)

            playing_status[guild_id] = {
                "message": message,
                "start_time": time.time(),
                "duration": duration,
                "title": title,
                "requester": requester,
                "extra_msg": extra_msg
            }

            bot.loop.create_task(update_progress_message(guild_id))
        except Exception as e:
            log(f"[X] Mesaj gönderme hatası: {e}")

@bot.event
async def on_ready():
    await bot.tree.sync()  # GLOBAL komut senkronizasyonu
    print("Slash komutları global olarak senkronize edildi.")
    log("[✓] Slash komutları global olarak senkronize edildi.")
    print(f"Bot aktif: {bot.user}")
    log(f"[✓] Bot aktif → {bot.user}")

@bot.tree.command(name="oymsg", description="Şarkı çal + opsiyonel mesaj")
@app_commands.describe(sarki="Şarkı adı veya link", mesaj="Opsiyonel mesaj")
async def oymsg(interaction: discord.Interaction, sarki: str, mesaj: str = None):
    if not interaction.user.voice or not interaction.user.voice.channel:
        await interaction.response.send_message("Ses kanalında olmalısın!", ephemeral=True)
        return

    vc = interaction.guild.voice_client
    if not vc:
        vc = await interaction.user.voice.channel.connect()

    gid = interaction.guild_id
    if gid not in queues:
        queues[gid] = []
    queues[gid].append({"query": sarki, "requester": interaction.user.display_name, "extra_msg": mesaj})
    text_channels[gid] = interaction.channel

    if vc.is_playing() or vc.is_paused():
        await interaction.response.send_message(
            f"✅ Sıraya eklendi: {sarki}" + (f"\nMesaj: {mesaj}" if mesaj else "")
        )
    else:
        await interaction.response.send_message(
            f"▶️ Başlatılıyor: {sarki}" + (f"\nMesaj: {mesaj}" if mesaj else "")
        )
        await play_next(gid)

@bot.tree.command(name="atla", description="Şarkıyı atla")
async def atla(interaction: discord.Interaction):
    async with skip_lock:
        vc = interaction.guild.voice_client
        if not vc or not vc.is_playing():
            await interaction.response.send_message("Şarkı çalmıyor", ephemeral=True)
            return
        vc.stop()
        await interaction.response.send_message("⏭️ Atlandı")

@bot.tree.command(name="dur", description="Duraklat")
async def dur(interaction: discord.Interaction):
    vc = interaction.guild.voice_client
    if vc and vc.is_playing():
        vc.pause()
        await interaction.response.send_message("⏸️ Duraklatıldı")
    else:
        await interaction.response.send_message("Çalma yok", ephemeral=True)

@bot.tree.command(name="devam", description="Devam ettir")
async def devam(interaction: discord.Interaction):
    vc = interaction.guild.voice_client
    if vc and vc.is_paused():
        vc.resume()
        await interaction.response.send_message("▶️ Devam")
    else:
        await interaction.response.send_message("Duraklatılmış şarkı yok", ephemeral=True)

@bot.tree.command(name="ses", description="Ses seviyesi (0-150)")
@app_commands.describe(level="0=sessiz, 100=normal")
async def ses(interaction: discord.Interaction, level: int):
    if level < 0 or level > 150:
        await interaction.response.send_message("0-150 arası", ephemeral=True)
        return
    vc = interaction.guild.voice_client
    if not vc or not hasattr(vc.source, 'volume'):
        await interaction.response.send_message("Şarkı çalmıyor", ephemeral=True)
        return
    vc.source.volume = min(level / 100, 1.5)
    await interaction.response.send_message(f"🔊 {level}%")

@bot.tree.command(name="temizle", description="Son mesajları siler")
@app_commands.describe(sayi="Silinecek mesaj sayısı (varsayılan 50)")
async def temizle(interaction: discord.Interaction, sayi: int = 50):
    if sayi < 1 or sayi > 100:
        await interaction.response.send_message("1-100 arası sayı gir", ephemeral=True)
        return
    if not interaction.channel.permissions_for(interaction.guild.me).manage_messages:
        await interaction.response.send_message("Bota mesaj silme izni ver", ephemeral=True)
        return
    if not interaction.user.guild_permissions.manage_messages:
        await interaction.response.send_message("Yetkin yok", ephemeral=True)
        return

    deleted = await interaction.channel.purge(limit=sayi)
    await interaction.response.send_message(f"🧹 {len(deleted)} mesaj silindi", ephemeral=True)

@bot.tree.command(name="guncelle", description="Bot asenkron işlerini günceller")
async def guncelle(interaction: discord.Interaction):
    gid = interaction.guild_id
    queues[gid] = []
    await interaction.response.send_message("✅ Kuyruk temizlendi ve asenkron işler güncellendi!", ephemeral=True)
    log(f"[i] {interaction.user} kuyruğu temizledi ve /guncelle kullandı.")

def start_bot():
    token = token_entry.get().strip()
    if not token:
        messagebox.showerror("Hata", "Token gir!")
        return
    save_token(token)
    start_btn.config(state="disabled")
    log("[*] Başlatılıyor...")
    def run():
        try:
            bot.run(token)
        except Exception as e:
            log(f"[X] {e}")
            start_btn.config(state="normal")
    threading.Thread(target=run, daemon=True).start()

root = tk.Tk()
root.title("FOX MUSIC BOT")
root.geometry("480x400")
root.resizable(False, False)
root.configure(bg="#1e1e1e")

frame = tk.Frame(root, bg="#1e1e1e")
frame.pack(pady=10)

tk.Label(frame, text="Bot Token", font=("Consolas", 12), fg="white", bg="#1e1e1e").grid(row=0, column=0, sticky="w")
token_entry = tk.Entry(frame, width=40, show="*", font=("Consolas", 11))
token_entry.grid(row=1, column=0, padx=5, pady=5)
token_entry.insert(0, load_token())

start_btn = tk.Button(frame, text="BOTU BAŞLAT", font=("Consolas", 12, "bold"),
                      bg="#2ecc71", fg="white", activebackground="#27ae60",
                      command=start_bot, width=20)
start_btn.grid(row=2, column=0, pady=10)

log_box = scrolledtext.ScrolledText(root, width=60, height=15, font=("Consolas", 10),
                                    bg="#252525", fg="white", state="disabled",
                                    bd=0, relief=tk.FLAT)
log_box.pack(padx=10, pady=(0,10), fill="both", expand=True)

root.mainloop()
