import os
import json
import uuid
import asyncio
from aiohttp import web
from aiogram import Bot, Dispatcher, F
from aiogram.types import Message, WebAppInfo, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.filters import CommandStart
from google import genai
from google.genai import types

BOT_TOKEN = os.environ.get("BOT_TOKEN")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")
APP_URL = os.environ.get("RENDER_EXTERNAL_URL", "").rstrip("/")

os.makedirs("data/audio", exist_ok=True)
os.makedirs("data/tracks", exist_ok=True)

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()
client = genai.Client(api_key=GEMINI_API_KEY)

PROMPT = """
Прослушай эту песню на английском языке. Сделай качественный разбор для изучения живого английского языка.
Верни ответ СТРОГО в формате JSON без markdown-оберток:
{
  "title": "Название песни (если удалось определить, иначе Аудиотрек)",
  "artist": "Исполнитель (если удалось определить)",
  "lines": [
    {
      "en": "Строчка на английском",
      "ru": "Художественный перевод по смыслу на русский (не дословный)",
      "note": "Краткое пояснение, если в строке есть игра слов или идиома (иначе пустая строка)"
    }
  ],
  "slang": [
    {
      "phrase": "Сленговое слово, фразовый глагол или выражение из песни",
      "meaning": "Подробное объяснение значения, контекста и как носители используют это в речи"
    }
  ]
}
"""

@dp.message(CommandStart())
async def start_cmd(message: Message):
    await message.answer(
        "👋 Привет! Отправь мне **любую песню (MP3)** или аудиофайл.\n\n"
        "Я прослушаю трек, переведу его с учетом живого смысла и сленга, разберу выражения и открою плеер в мини-приложении!",
        parse_mode="Markdown"
    )

@dp.message(F.audio | F.voice | F.document)
async def handle_audio(message: Message):
    file_obj = message.audio or message.voice or message.document
    if message.document and not (message.document.mime_type or "").startswith("audio"):
        await message.answer("Пожалуйста, отправь именно аудиофайл (MP3, M4A, OGG).")
        return

    status_msg = await message.answer("🎧 Скачиваю трек и отправляю нейросети на разбор сленга... Это займет 15–30 секунд.")

    track_id = str(uuid.uuid4())[:8]
    audio_path = f"data/audio/{track_id}.mp3"
    json_path = f"data/tracks/{track_id}.json"

    try:
        file_info = await bot.get_file(file_obj.file_id)
        await bot.download_file(file_info.file_path, destination=audio_path)

        uploaded_file = client.files.upload(file=audio_path)
        response = client.models.generate_content(
            model="gemini-3.5-flash-lite",,
            contents=[uploaded_file, PROMPT],
            config=types.GenerateContentConfig(response_mime_type="application/json")
        )

        parsed_data = json.loads(response.text)
        if message.audio and message.audio.title:
            parsed_data["title"] = message.audio.title
        if message.audio and message.audio.performer:
            parsed_data["artist"] = message.audio.performer

        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(parsed_data, f, ensure_ascii=False, indent=2)

        web_url = f"{APP_URL}/?id={track_id}"
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🎵 Слушать и читать разбор сленга", web_app=WebAppInfo(url=web_url))]
        ])

        await status_msg.edit_text(
            f"✅ **Разбор готов!**\nТрек: *{parsed_data.get('title', 'Аудио')}*\nНайдено выражений: {len(parsed_data.get('slang', []))}",
            reply_markup=kb,
            parse_mode="Markdown"
        )
    except Exception as e:
        await status_msg.edit_text(f"❌ Ошибка при обработке трека: {str(e)[:200]}")

async def serve_index(request):
    return web.FileResponse("index.html")

async def serve_track_data(request):
    track_id = request.match_info["track_id"]
    path = f"data/tracks/{track_id}.json"
    if not os.path.exists(path):
        return web.json_response({"error": "Not found"}, status=404)
    with open(path, "r", encoding="utf-8") as f:
        return web.json_response(json.load(f))

async def serve_audio(request):
    track_id = request.match_info["track_id"]
    path = f"data/audio/{track_id}.mp3"
    if not os.path.exists(path):
        return web.Response(status=404)
    return web.FileResponse(path)

async def main():
    app = web.Application()
    app.router.add_get("/", serve_index)
    app.router.add_get("/api/track/{track_id}", serve_track_data)
    app.router.add_get("/audio/{track_id}.mp3", serve_audio)

    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.environ.get("PORT", 10000))
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()

    await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
