import tkinter as tk
from tkinter import messagebox, scrolledtext
import threading
import asyncio
import discord
from discord.ext import commands
from discord import app_commands, Embed
import yt_dlp
import json
import os
import time
import requests
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor
import random

# ==================== AYARLAR ====================
CONFIG_FILE = "bot_config.json"
LOG_FILE = "log.json"

ytdlp_opts = {
    "format": "bestaudio/best",
    "quiet": True,
    "default_search": "ytsearch",
    "noplaylist": True,
    "no_warnings": True,
}
ytdlp_playlist_opts = {
    "quiet": True,
    "extract_flat": True,
    "skip_download": True,
}
ffmpeg_opts_normal = {
    "before_options": "-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5",
    "options": '-vn',
}

intents = discord.Intents.default()
intents.message_content = True
intents.voice_states = True

bot = commands.Bot(command_prefix="!", intents=intents)

queues = {}
text_channels = {}
playing_status = {}
active_guilds = {}
executor = ThreadPoolExecutor(max_workers=6)
loop_mode = {}
webhook_url = ""
test_guild_id_global = ""

# ==================== CONFIG & LOG ====================
def load_config():
    global test_guild_id_global, webhook_url
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                test_guild_id_global = data.get("test_guild_id", "")
                webhook_url = data.get("webhook_url", "")
                return data.get("token", ""), test_guild_id_global, webhook_url
        except:
            return "", "", ""
    return "", "", ""

def save_config(token="", test_id="", webhook=""):
    try:
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump({
                "token": token,
                "test_guild_id": test_id,
                "webhook_url": webhook
            }, f, ensure_ascii=False, indent=4)
    except:
        pass

def save_play_log(entry):
    logs = []
    if os.path.exists(LOG_FILE):
        try:
            with open(LOG_FILE, "r", encoding="utf-8") as f:
                logs = json.load(f)
        except:
            pass
    logs.append(entry)
    try:
        with open(LOG_FILE, "w", encoding="utf-8") as f:
            json.dump(logs, f, ensure_ascii=False, indent=4)
    except:
        pass

def log(msg):
    timestamp = datetime.now().strftime("%H:%M:%S")
    full = f"[{timestamp}] {msg}"
    def update():
        if 'log_box' in globals():
            log_box.config(state="normal")
            log_box.insert(tk.END, full + "\n")
            log_box.see(tk.END)
            log_box.config(state="disabled")
    root.after(0, update)
    print(full)

def send_webhook(msg):
    if webhook_url.strip():
        try:
            requests.post(webhook_url, json={"content": msg})
        except:
            pass

# ==================== YARDIMCI ====================
def seconds_to_mmss(s: int):
    return f"{s // 60}:{s % 60:02d}"

def format_progress_bar(elapsed: int, total: int, length: int = 15):
    if total <= 0:
        return "─" * length
    filled = int(length * elapsed / total)
    return "█" * filled + "─" * (length - filled)

def extract_info_sync(query, playlist=False):
    opts = ytdlp_playlist_opts if playlist else ytdlp_opts
    with yt_dlp.YoutubeDL(opts) as ydl:
        return ydl.extract_info(query, download=False)

def update_active():
    active_listbox.delete(0, tk.END)
    if not active_guilds:
        active_listbox.insert(tk.END, "→ Şu anda müzik çalan sunucu yok")
    for info in active_guilds.values():
        active_listbox.insert(tk.END, f"🎵 {info['name']} → {info['current_song']} ({info['requester']})")

# ==================== MÜZİK SİSTEMİ ====================
async def update_progress_message(guild_id: int):
    while guild_id in playing_status:
        status = playing_status[guild_id]
        elapsed = int(time.time() - status["start_time"])
        if elapsed >= status["duration"]:
            break
        bar = format_progress_bar(elapsed, status["duration"])
        embed = Embed(title="ŞİMDİ ÇALIYOR", color=0x1DB954)
        embed.add_field(name="Şarkı", value=f"__{status['title']}__", inline=False)
        embed.add_field(name="İsteyen", value=status["requester"], inline=True)
        embed.add_field(name="Süre", value=f"{seconds_to_mmss(elapsed)} / {seconds_to_mmss(status['duration'])}", inline=True)
        embed.add_field(name="İlerleme", value=bar, inline=False)
        if status.get("extra_msg"):
            embed.add_field(name="Mesaj", value=status["extra_msg"], inline=False)
        embed.set_footer(text="Ses kanalında çalıyor")
        try:
            await status["message"].edit(embed=embed)
        except:
            break
        await asyncio.sleep(5)
    playing_status.pop(guild_id, None)

async def play_next(guild_id: int):
    guild = bot.get_guild(guild_id)
    if not guild or not guild.voice_client:
        return
    vc = guild.voice_client
    if guild_id not in queues or not queues[guild_id]:
        if loop_mode.get(guild_id) == "kuyruk":
            if playing_status.get(guild_id):
                queues[guild_id] = queues.get(guild_id, [])[:]
                if queues[guild_id]:
                    await play_next(guild_id)
                    return
        try:
            await vc.disconnect()
        except:
            pass
        log("Kuyruk bitti → Ayrıldı")
        playing_status.pop(guild_id, None)
        active_guilds.pop(guild_id, None)
        root.after(0, update_active)
        return

    song = queues[guild_id].pop(0)
    query = song["query"]
    requester = song["requester"]
    extra_msg = song.get("extra_msg")

    try:
        info = await asyncio.get_event_loop().run_in_executor(executor, extract_info_sync, query, False)
        if "entries" in info:
            info = info["entries"][0]
        url = info["url"]
        title = info.get("title", "Bilinmeyen Şarkı")
        duration = info.get("duration", 300) or 300
    except Exception as e:
        log(f"Şarkı bilgisi alınamadı: {e}")
        ch = text_channels.get(guild_id)
        if ch:
            await ch.send(f"❌ **{query}** yüklenemedi, atlanıyor.")
        await play_next(guild_id)
        return

    try:
        source = discord.FFmpegPCMAudio(url, **ffmpeg_opts_normal)
        source = discord.PCMVolumeTransformer(source, volume=1.0)
    except Exception as e:
        log(f"FFmpeg hatası: {e}")
        ch = text_channels.get(guild_id)
        if ch:
            await ch.send("❌ FFmpeg hatası! ffmpeg.exe klasörde mi?")
        await play_next(guild_id)
        return

    def after(error):
        if error:
            log(f"Çalma hatası: {error}")
        asyncio.run_coroutine_threadsafe(play_next(guild_id), bot.loop)

    ch = text_channels.get(guild_id)
    if ch:
        try:
            embed = Embed(title="ŞİMDİ ÇALIYOR", color=0x1DB954)
            embed.add_field(name="Şarkı", value=f"__{title}__", inline=False)
            embed.add_field(name="İsteyen", value=requester, inline=True)
            embed.add_field(name="Süre", value=f"0:00 / {seconds_to_mmss(duration)}", inline=True)
            embed.add_field(name="İlerleme", value="─" * 15, inline=False)
            if extra_msg:
                embed.add_field(name="Mesaj", value=extra_msg, inline=False)
            embed.set_footer(text="Ses kanalında çalıyor")
            msg = await ch.send(embed=embed)
            playing_status[guild_id] = {
                "message": msg,
                "start_time": time.time(),
                "duration": duration,
                "title": title,
                "requester": requester,
                "extra_msg": extra_msg
            }
            bot.loop.create_task(update_progress_message(guild_id))
        except Exception as e:
            log(f"Embed hatası: {e}")

    active_guilds[guild_id] = {"name": guild.name, "current_song": title, "requester": requester}
    root.after(0, update_active)

    save_play_log({"zaman": datetime.now().isoformat(), "sunucu": guild.name, "şarkı": title, "isteyen": requester, "süre": duration})
    send_webhook(f"🎵 **{title}** çalınıyor → {guild.name} ({requester})")

    log(f"Şarkı çalınıyor: {title}")
    vc.play(source, after=after)

# ==================== TÜM KOMUTLAR (EKSİKSİZ!) ====================
@bot.event
async def on_ready():
    log(f"Bot aktif → {bot.user}")
    send_webhook(f"✅ Bot aktif oldu! {bot.user}")
    await bot.tree.sync()
    log("Tüm slash komutlar yüklendi")

@bot.tree.command(name="cal", description="Şarkı çal + isteğe bağlı mesaj")
@app_commands.describe(sarki="Şarkı adı veya YouTube linki", mesaj="Ek mesaj")
async def cal(interaction: discord.Interaction, sarki: str, mesaj: str = None):
    await interaction.response.defer()
    if not interaction.user.voice or not interaction.user.voice.channel:
        await interaction.edit_original_response(content="Ses kanalında olman lazım amk!")
        return
    vc = interaction.guild.voice_client
    if not vc:
        try:
            vc = await interaction.user.voice.channel.connect()
            await asyncio.sleep(2)
        except Exception as e:
            await interaction.edit_original_response(content="Ses kanalına bağlanamadım!")
            log(f"Bağlantı hatası: {e}")
            return
    gid = interaction.guild_id
    queues.setdefault(gid, [])
    queues[gid].append({"query": sarki, "requester": interaction.user.display_name, "extra_msg": mesaj})
    text_channels[gid] = interaction.channel
    if vc.is_playing() or vc.is_paused():
        await interaction.edit_original_response(content=f"**{sarki}** sıraya eklendi!" + (f"\n{mesaj}" if mesaj else ""))
    else:
        await interaction.edit_original_response(content=f"**{sarki}** çalıyor!" + (f"\n{mesaj}" if mesaj else ""))
        await play_next(gid)

@bot.tree.command(name="724", description="Sanatçının en iyi şarkılarını 7/24 çal")
@app_commands.describe(sanatci="Sanatçı adı")
async def yirmidort(interaction: discord.Interaction, sanatci: str):
    await interaction.response.defer()
    if not interaction.user.voice or not interaction.user.voice.channel:
        await interaction.edit_original_response(content="Ses kanalında olman lazım!")
        return
    vc = interaction.guild.voice_client
    if not vc:
        try:
            vc = await interaction.user.voice.channel.connect()
            await asyncio.sleep(2)
        except:
            await interaction.edit_original_response(content="Bağlanamadım!")
            return
    gid = interaction.guild_id
    queues.setdefault(gid, [])
    text_channels[gid] = interaction.channel
    search_query = f"ytsearch12:{sanatci} en iyi şarkılar"
    try:
        result = await asyncio.get_event_loop().run_in_executor(executor, extract_info_sync, search_query, True)
        if not result or not result.get("entries"):
            await interaction.edit_original_response(content=f"{sanatci} için şarkı bulamadım.")
            return
        added = 0
        for entry in result["entries"][:12]:
            if entry.get("id"):
                url = f"https://www.youtube.com/watch?v={entry['id']}"
                queues[gid].append({
                    "query": url,
                    "requester": f"{interaction.user.display_name} (7/24)",
                    "extra_msg": sanatci
                })
                added += 1
        await interaction.edit_original_response(content=f"{sanatci}'ın {added} şarkısı sıraya eklendi! 7/24 aktif.")
        if not vc.is_playing():
            await play_next(gid)
    except Exception as e:
        await interaction.edit_original_response(content="Bir hata oldu, tekrar dene.")
        log(f"7/24 hatası: {e}")

@bot.tree.command(name="stop-724", description="7/24 modunu kapat")
async def durdur_yirmidort(interaction: discord.Interaction):
    await interaction.response.defer()
    gid = interaction.guild_id
    vc = interaction.guild.voice_client
    if gid in queues:
        queues[gid].clear()
    if vc and (vc.is_playing() or vc.is_paused()):
        vc.stop()
    await interaction.edit_original_response(content="7/24 modu kapatıldı!")

@bot.tree.command(name="atla", description="Şu anki şarkıyı atla")
async def atla(interaction: discord.Interaction):
    await interaction.response.defer()
    vc = interaction.guild.voice_client
    if vc and vc.is_playing():
        vc.stop()
        await interaction.edit_original_response(content="Şarkı atlandı!")
    else:
        await interaction.edit_original_response(content="Çalan şarkı yok.")

@bot.tree.command(name="duraklat", description="Müziği duraklat")
async def duraklat(interaction: discord.Interaction):
    await interaction.response.defer()
    vc = interaction.guild.voice_client
    if vc and vc.is_playing():
        vc.pause()
        await interaction.edit_original_response(content="Müzik duraklatıldı.")
    else:
        await interaction.edit_original_response(content="Zaten çalmıyor.")

@bot.tree.command(name="devam", description="Duraklatılmış müziğe devam et")
async def devam(interaction: discord.Interaction):
    await interaction.response.defer()
    vc = interaction.guild.voice_client
    if vc and vc.is_paused():
        vc.resume()
        await interaction.edit_original_response(content="Müzik devam ediyor.")
    else:
        await interaction.edit_original_response(content="Duraklatılmış müzik yok.")

@bot.tree.command(name="ses", description="Ses seviyesini ayarla (0-150)")
@app_commands.describe(seviye="Ses seviyesi")
async def ses(interaction: discord.Interaction, seviye: int):
    await interaction.response.defer()
    if not 0 <= seviye <= 150:
        await interaction.edit_original_response(content="0-150 arası gir la!")
        return
    vc = interaction.guild.voice_client
    if vc and vc.source:
        vc.source.volume = seviye / 100
        await interaction.edit_original_response(content=f"Ses seviyesi {seviye}% oldu.")
    else:
        await interaction.edit_original_response(content="Şu anda müzik çalmıyor.")

@bot.tree.command(name="kuyruk", description="Kuyruğu göster")
async def kuyruk(interaction: discord.Interaction):
    await interaction.response.defer()
    gid = interaction.guild_id
    if gid not in queues or not queues[gid]:
        await interaction.edit_original_response(content="Kuyruk boş!")
        return
    embed = Embed(title="MÜZİK KUYRUK", color=0x1DB954)
    current = playing_status.get(gid)
    if current:
        embed.add_field(name="Şimdi Çalıyor", value=f"**{current['title']}** - {current['requester']}", inline=False)
    queue_list = ""
    for i, song in enumerate(queues[gid][:20], 1):
        title = song.get("title", "Yükleniyor...")
        requester = song["requester"]
        queue_list += f"`{i}.` **{title}** - {requester}\n"
    embed.add_field(name=f"Sıradaki ({len(queues[gid])} şarkı)", value=queue_list or "Boş", inline=False)
    embed.set_footer(text=f"Tekrar: {loop_mode.get(gid, 'kapalı').capitalize()}")
    await interaction.edit_original_response(embed=embed)

@bot.tree.command(name="simdi-calan", description="Şu an çalan şarkı detayları")
async def simdi_calan(interaction: discord.Interaction):
    await interaction.response.defer()
    gid = interaction.guild_id
    status = playing_status.get(gid)
    if not status:
        await interaction.edit_original_response(content="Şu anda şarkı çalmıyor.")
        return
    elapsed = int(time.time() - status["start_time"])
    bar = format_progress_bar(elapsed, status["duration"])
    embed = Embed(title="ŞİMDİ ÇALIYOR", color=0x1DB954)
    embed.add_field(name="Şarkı", value=f"__{status['title']}__", inline=False)
    embed.add_field(name="İsteyen", value=status["requester"], inline=True)
    embed.add_field(name="Süre", value=f"{seconds_to_mmss(elapsed)} / {seconds_to_mmss(status['duration'])}", inline=True)
    embed.add_field(name="İlerleme", value=bar, inline=False)
    if status.get("extra_msg"):
        embed.add_field(name="Mesaj", value=status["extra_msg"], inline=False)
    embed.set_footer(text="Ses kanalında çalıyor")
    await interaction.edit_original_response(embed=embed)

@bot.tree.command(name="kuyruk-temizle", description="Kuyruğu temizle")
async def kuyruk_temizle(interaction: discord.Interaction):
    await interaction.response.defer()
    gid = interaction.guild_id
    if gid in queues:
        queues[gid].clear()
    await interaction.edit_original_response(content="Kuyruk temizlendi! (Şu anki devam eder)")

@bot.tree.command(name="karistir", description="Kuyruğu karıştır")
async def karistir(interaction: discord.Interaction):
    await interaction.response.defer()
    gid = interaction.guild_id
    if gid in queues and queues[gid]:
        random.shuffle(queues[gid])
        await interaction.edit_original_response(content="Kuyruk karıştırıldı!")
    else:
        await interaction.edit_original_response(content="Kuyruk boş zaten.")

@bot.tree.command(name="kaldir", description="Kuyruktan şarkı kaldır")
@app_commands.describe(sira="Sıra numarası")
async def kaldir(interaction: discord.Interaction, sira: int):
    await interaction.response.defer()
    gid = interaction.guild_id
    if gid not in queues or not queues[gid]:
        await interaction.edit_original_response(content="Kuyruk boş!")
        return
    if not 1 <= sira <= len(queues[gid]):
        await interaction.edit_original_response(content="Geçersiz numara!")
        return
    removed = queues[gid].pop(sira - 1)
    title = removed.get("title", "Bilinmeyen Şarkı")
    await interaction.edit_original_response(content=f"**{title}** kaldırıldı!")

@bot.tree.command(name="tekrar", description="Tekrar modu")
@app_commands.describe(mod="kapalı / tek / kuyruk")
async def tekrar(interaction: discord.Interaction, mod: str):
    await interaction.response.defer()
    if mod not in ["kapalı", "tek", "kuyruk"]:
        await interaction.edit_original_response(content="Mod: kapalı / tek / kuyruk")
        return
    loop_mode[interaction.guild_id] = mod if mod != "kapalı" else None
    await interaction.edit_original_response(content=f"Tekrar modu: **{mod.capitalize()}**")

@bot.tree.command(name="sil", description="Mesajları sil (1-200)")
@app_commands.describe(miktar="Silinecek mesaj sayısı")
async def sil(interaction: discord.Interaction, miktar: int = 50):
    await interaction.response.defer()
    if not 1 <= miktar <= 200:
        await interaction.edit_original_response(content="1-200 arası gir amk!")
        return
    if not interaction.channel.permissions_for(interaction.guild.me).manage_messages:
        await interaction.edit_original_response(content="Mesaj silme iznim yok!")
        return
    try:
        deleted = await interaction.channel.purge(limit=miktar + 1)
        await interaction.edit_original_response(content=f"{len(deleted)-1} mesaj sildim kral!")
    except Exception as e:
        await interaction.edit_original_response(content="Silme hatası oldu.")
        log(f"Sil hatası: {e}")

# ==================== BOT BAŞLATMA ====================
def start_bot():
    token = token_entry.get().strip()
    test_id = test_guild_entry.get().strip()
    webhook = webhook_entry.get().strip()
    if not token:
        messagebox.showerror("Hata", "Token girmedin amk!")
        return
    save_config(token, test_id, webhook)
    global webhook_url
    webhook_url = webhook
    start_btn.config(state="disabled", text="ÇALIŞIYOR...")
    log("Bot başlatılıyor...")

    def run_bot():
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        loop.run_until_complete(bot.start(token))

    threading.Thread(target=run_bot, daemon=True).start()

# ==================== ŞIK GUI ====================
root = tk.Tk()
root.title("JR.FOX MÜZİK BOT - TAM SÜRÜM")
root.geometry("900x750")
root.configure(bg="#0d1117")

frame = tk.Frame(root, bg="#0d1117")
frame.pack(fill="both", expand=True, padx=50, pady=40)

tk.Label(frame, text="JR.FOX MÜZİK BOT", font=("Segoe UI", 32, "bold"), fg="#58a6ff", bg="#0d1117").pack(pady=30)

settings = tk.LabelFrame(frame, text="Ayarlar", fg="#8b949e", bg="#161b22", font=("Segoe UI", 12, "bold"), padx=30, pady=25)
settings.pack(fill="x", pady=10)

tk.Label(settings, text="Bot Tokeni", fg="#c9d1d9", bg="#161b22").grid(row=0, column=0, sticky="w")
token_entry = tk.Entry(settings, width=70, show="*", font=("Consolas", 11), bg="#0d1117", fg="#c9d1d9")
token_entry.grid(row=1, column=0, pady=10)

tk.Label(settings, text="Test Sunucu ID", fg="#c9d1d9", bg="#161b22").grid(row=2, column=0, sticky="w")
test_guild_entry = tk.Entry(settings, width=70, font=("Consolas", 11), bg="#0d1117", fg="#c9d1d9")
test_guild_entry.grid(row=3, column=0, pady=10)

tk.Label(settings, text="Webhook URL", fg="#c9d1d9", bg="#161b22").grid(row=4, column=0, sticky="w")
webhook_entry = tk.Entry(settings, width=70, font=("Consolas", 11), bg="#0d1117", fg="#c9d1d9")
webhook_entry.grid(row=5, column=0, pady=10)

start_btn = tk.Button(frame, text="BOTU BAŞLAT", font=("Segoe UI", 18, "bold"), bg="#238636", fg="white", padx=40, pady=15, command=start_bot)
start_btn.pack(pady=30)

tk.Label(frame, text="Aktif Çalan Sunucular", font=("Segoe UI", 14, "bold"), fg="#58a6ff", bg="#0d1117").pack(anchor="w")
active_listbox = tk.Listbox(frame, height=8, font=("Segoe UI", 11), bg="#161b22", fg="#c9d1d9")
active_listbox.pack(fill="x", pady=5)

tk.Label(frame, text="Konsol", font=("Segoe UI", 14, "bold"), fg="#58a6ff", bg="#0d1117").pack(anchor="w", pady=(20,5))
log_box = scrolledtext.ScrolledText(frame, height=12, font=("Consolas", 10), bg="#161b22", fg="#a5d6ff", state="disabled")
log_box.pack(fill="both", expand=True, pady=5)

tk.Label(frame, text="JR.FOX Music © 2026 - Tüm Komutlar Dahil", fg="#8b949e", bg="#0d1117").pack(pady=20)

token_val, test_id, webhook_val = load_config()
token_entry.insert(0, token_val)
test_guild_entry.insert(0, test_id)
webhook_entry.insert(0, webhook_val)

log("Panel hazır. Tüm komutlar yüklü, donma yok.")

root.mainloop()
