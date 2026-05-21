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

# ==================== AYARLAR ====================
CONFIG_FILE = "bot_config.json"

ytdlp_opts = {
    "format": "bestaudio[ext=opus]/bestaudio[ext=webm]/bestaudio/best",
    "quiet": True,
    "default_search": "ytsearch",
    "noplaylist": True,
}

ytdlp_playlist_opts = {
    "quiet": True,
    "extract_flat": True,
    "skip_download": True,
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
playing_status = {}

# ==================== CONFIG ====================
def load_config():
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data.get("token", ""), data.get("test_guild_id", "")
        except Exception as e:
            log(f"[X] Config okuma hatası: {e}")
            return "", ""
    return "", ""

def save_config(token="", test_guild_id=""):
    try:
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump({"token": token, "test_guild_id": test_guild_id}, f, ensure_ascii=False, indent=2)
    except Exception as e:
        log(f"[X] Config kaydetme hatası: {e}")

def log(msg: str):
    if 'log_box' in globals():
        log_box.config(state="normal")
        log_box.insert(tk.END, msg + "\n")
        log_box.see(tk.END)
        log_box.config(state="disabled")
    print(msg)  # Konsola da yaz

def seconds_to_mmss(s: int):
    return f"{s // 60}:{s % 60:02d}"

def format_progress_bar(elapsed: int, total: int, length: int = 15):
    if total == 0:
        return "─" * length
    filled = int(length * elapsed / total)
    return "█" * filled + "─" * (length - filled)

# ==================== MÜZİK SİSTEMİ ====================
async def update_progress_message(guild_id: int):
    while guild_id in playing_status:
        status = playing_status[guild_id]
        elapsed = int(time.time() - status["start_time"])
        if elapsed >= status["duration"]:
            break

        bar = format_progress_bar(elapsed, status["duration"])
        embed = Embed(title="🎶 ŞİMDİ ÇALIYOR", color=0x1DB954)
        embed.add_field(name="🎵 Şarkı", value=f"__{status['title']}__", inline=False)
        embed.add_field(name="👤 İsteyen", value=status["requester"], inline=True)
        embed.add_field(name="⏰ Süre", value=f"{seconds_to_mmss(elapsed)} / {seconds_to_mmss(status['duration'])}", inline=True)
        embed.add_field(name="⏳ İlerleme", value=bar, inline=False)
        if status.get("extra_msg"):
            embed.add_field(name="💬 Mesaj", value=status["extra_msg"], inline=False)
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
        try:
            await vc.disconnect()
        except:
            pass
        log(f"[i] Kuyruk bitti → Ayrıldı")
        playing_status.pop(guild_id, None)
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
            duration = info.get("duration", 0) or 300
    except Exception as e:
        log(f"[X] Şarkı yüklenemedi: {e}")
        await play_next(guild_id)
        return

    source = discord.FFmpegPCMAudio(url, **ffmpeg_opts)
    source = discord.PCMVolumeTransformer(source, volume=1.0)

    def after(err):
        if err:
            log(f"[X] Çalma hatası: {err}")
        asyncio.run_coroutine_threadsafe(play_next(guild_id), bot.loop)

    vc.play(source, after=after)
    log(f"[+] Çalıyor: {title}")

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
            msg = await ch.send(embed=embed)
            playing_status[guild_id] = {
                "message": msg, "start_time": time.time(), "duration": duration,
                "title": title, "requester": requester, "extra_msg": extra_msg
            }
            bot.loop.create_task(update_progress_message(guild_id))
        except Exception as e:
            log(f"[X] Embed hatası: {e}")

# ==================== BOT HAZIR ====================
@bot.event
async def on_ready():
    log(f"[✓] Bot aktif → {bot.user}")
    test_id_str = test_guild_entry.get().strip()
    if test_id_str.isdigit():
        test_id = int(test_id_str)
        guild_obj = discord.Object(id=test_id)
        bot.tree.copy_global_to(guild=guild_obj)
        synced = await bot.tree.sync(guild=guild_obj)
        log(f"[✓] TEST SUNUCUYA {len(synced)} komut ANINDA yüklendi!")
    else:
        synced = await bot.tree.sync()
        log(f"[✓] Global {len(synced)} komut sync edildi (1 saate kadar görünür)")

# ==================== KOMUTLAR - HEPSİNDE DEFER VAR ====================
@bot.tree.command(name="oymsg", description="Şarkı çal + mesaj")
@app_commands.describe(sarki="Şarkı adı/link", mesaj="Mesaj")
async def oymsg(interaction: discord.Interaction, sarki: str, mesaj: str = None):
    await interaction.response.defer(thinking=True)
    if not interaction.user.voice or not interaction.user.voice.channel:
        await interaction.followup.send("Ses kanalında ol!", ephemeral=True)
        return

    vc = interaction.guild.voice_client
    if not vc:
        try:
            vc = await interaction.user.voice.channel.connect()
            await asyncio.sleep(2)
        except:
            await interaction.followup.send("Bağlanamadım!", ephemeral=True)
            return

    gid = interaction.guild_id
    queues.setdefault(gid, [])
    queues[gid].append({"query": sarki, "requester": interaction.user.display_name, "extra_msg": mesaj})
    text_channels[gid] = interaction.channel

    if vc.is_playing() or vc.is_paused():
        await interaction.followup.send(f"✅ Sıraya eklendi: **{sarki}**" + (f"\n💬 {mesaj}" if mesaj else ""))
    else:
        await interaction.followup.send(f"▶️ Çalıyor: **{sarki}**" + (f"\n💬 {mesaj}" if mesaj else ""))
        await play_next(gid)

@bot.tree.command(name="724", description="Sanatçı 7/24 mod")
@app_commands.describe(sanatci="Sanatçı adı")
async def yirmidort(interaction: discord.Interaction, sanatci: str):
    await interaction.response.defer(thinking=True)
    if not interaction.user.voice or not interaction.user.voice.channel:
        await interaction.followup.send("Ses kanalında ol!", ephemeral=True)
        return

    vc = interaction.guild.voice_client
    if not vc:
        try:
            vc = await interaction.user.voice.channel.connect()
            await asyncio.sleep(2)
        except:
            await interaction.followup.send("Bağlanamadım!", ephemeral=True)
            return

    gid = interaction.guild_id
    queues.setdefault(gid, [])
    text_channels[gid] = interaction.channel

    try:
        with yt_dlp.YoutubeDL(ytdlp_playlist_opts) as ydl:
            result = ydl.extract_info(f"ytsearch12:{sanatci} en iyi şarkılar", download=False)

        if not result.get("entries"):
            await interaction.followup.send(f"**{sanatci}** için şarkı bulunamadı.", ephemeral=True)
            return

        added = 0
        for entry in result["entries"][:12]:
            if entry.get("id"):
                url = f"https://www.youtube.com/watch?v={entry['id']}"
                queues[gid].append({
                    "query": url,
                    "requester": f"{interaction.user.display_name} (724)",
                    "extra_msg": f"🎤 {sanatci}"
                })
                added += 1

        await interaction.followup.send(f"✅ **{sanatci}**'ın **{added}** şarkısı sıraya eklendi! 7/24 aktif 🔥")
        if not vc.is_playing():
            await play_next(gid)
    except Exception as e:
        await interaction.followup.send("Hata oldu, tekrar dene.", ephemeral=True)
        log(f"[X] 724 hatası: {e}")

@bot.tree.command(name="atla", description="Şarkıyı atla")
async def atla(interaction: discord.Interaction):
    await interaction.response.defer(thinking=True)
    vc = interaction.guild.voice_client
    if vc and vc.is_playing():
        vc.stop()
        await interaction.followup.send("⏭️ Atlandı!")
    else:
        await interaction.followup.send("Çalan şarkı yok.", ephemeral=True)

@bot.tree.command(name="dur", description="Duraklat")
async def dur(interaction: discord.Interaction):
    await interaction.response.defer(thinking=True)
    vc = interaction.guild.voice_client
    if vc and vc.is_playing():
        vc.pause()
        await interaction.followup.send("⏸️ Duraklatıldı")
    else:
        await interaction.followup.send("Çalma yok.", ephemeral=True)

@bot.tree.command(name="devam", description="Devam et")
async def devam(interaction: discord.Interaction):
    await interaction.response.defer(thinking=True)
    vc = interaction.guild.voice_client
    if vc and vc.is_paused():
        vc.resume()
        await interaction.followup.send("▶️ Devam")
    else:
        await interaction.followup.send("Duraklatılmış yok.", ephemeral=True)

@bot.tree.command(name="ses", description="Ses ayarla")
@app_commands.describe(level="0-150")
async def ses(interaction: discord.Interaction, level: int):
    await interaction.response.defer(thinking=True)
    if not 0 <= level <= 150:
        await interaction.followup.send("0-150 arası!", ephemeral=True)
        return
    vc = interaction.guild.voice_client
    if vc and vc.source:
        vc.source.volume = level / 100
        await interaction.followup.send(f"🔊 Ses: {level}%")
    else:
        await interaction.followup.send("Şarkı çalmıyor.", ephemeral=True)

@bot.tree.command(name="temizle", description="Mesaj sil")
@app_commands.describe(sayi="Kaç tane")
async def temizle(interaction: discord.Interaction, sayi: int = 50):
    await interaction.response.defer(thinking=True)
    if not 1 <= sayi <= 100:
        await interaction.followup.send("1-100 arası!", ephemeral=True)
        return
    if not interaction.channel.permissions_for(interaction.guild.me).manage_messages:
        await interaction.followup.send("Mesaj silme iznim yok.", ephemeral=True)
        return
    deleted = await interaction.channel.purge(limit=sayi)
    await interaction.followup.send(f"🧹 {len(deleted)} mesaj silindi.", ephemeral=True)

@bot.tree.command(name="guncelle", description="Komutları sync et")
async def guncelle(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True)
    queues[interaction.guild_id] = []
    test_id_str = test_guild_entry.get().strip()
    if test_id_str.isdigit():
        test_id = int(test_id_str)
        if interaction.guild_id == test_id:
            obj = discord.Object(id=test_id)
            bot.tree.copy_global_to(guild=obj)
            synced = await bot.tree.sync(guild=obj)
            msg = "TEST SUNUCUYA anında sync!"
        else:
            synced = await bot.tree.sync()
            msg = "Global sync yapıldı."
    else:
        synced = await bot.tree.sync()
        msg = "Global sync yapıldı."
    await interaction.followup.send(f"✅ Kuyruk temizlendi!\n{msg}", ephemeral=True)

# ==================== GUI ====================
def start_bot():
    token = token_entry.get().strip()
    test_id = test_guild_entry.get().strip()
    if not token:
        messagebox.showerror("Hata", "Token gir la!")
        return
    save_config(token, test_id)
    start_btn.config(state="disabled")
    log("[*] Bot başlatılıyor...")
    threading.Thread(target=lambda: bot.run(token), daemon=True).start()

root = tk.Tk()
root.title("JR.FOX MUSIC BOT")
root.geometry("560x560")
root.configure(bg="#1e1e1e")

frame = tk.Frame(root, bg="#1e1e1e")
frame.pack(pady=20)

tk.Label(frame, text="Bot Token", font=("Consolas", 14), fg="white", bg="#1e1e1e").grid(row=0, column=0, pady=10)
token_entry = tk.Entry(frame, width=50, show="*", font=("Consolas", 12))
token_entry.grid(row=1, column=0, pady=5)

tk.Label(frame, text="Test Sunucu ID (boş = global)", font=("Consolas", 12), fg="#00ff88", bg="#1e1e1e").grid(row=2, column=0, pady=(20,5))
test_guild_entry = tk.Entry(frame, width=50, font=("Consolas", 12))
test_guild_entry.grid(row=3, column=0, pady=5)

token_from_file, guild_from_file = load_config()
token_entry.insert(0, token_from_file)
test_guild_entry.insert(0, guild_from_file)

start_btn = tk.Button(frame, text="BOTU BAŞLAT", font=("Consolas", 14, "bold"), bg="#2ecc71", fg="white", width=30, height=2, command=start_bot)
start_btn.grid(row=4, column=0, pady=30)

log_box = scrolledtext.ScrolledText(root, width=75, height=22, font=("Consolas", 10), bg="#252525", fg="#00ff00", state="disabled")
log_box.pack(padx=20, fill="both", expand=True)

root.mainloop()
