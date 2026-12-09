import asyncio
import json
import os

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandStart
from aiogram.types import Message
from google import genai
from google.genai import types

TOKEN = os.environ["BOT_TOKEN"]
MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
DB_PATH = "brands.json"

client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])  # читает ANTHROPIC_API_KEY из окружения
dp = Dispatcher()


def load() -> dict:
    if os.path.exists(DB_PATH):
        with open(DB_PATH, encoding="utf-8") as f:
            return json.load(f)
    return {}


def save(db: dict) -> None:
    with open(DB_PATH, "w", encoding="utf-8") as f:
        json.dump(db, f, ensure_ascii=False, indent=2)


def get_profile(chat_id: int) -> dict:
    return load().get(str(chat_id), {"tone": "", "ban": [], "audience": "", "rules": ""})


def set_field(chat_id: int, key: str, value) -> None:
    db = load()
    p = db.get(str(chat_id), {"tone": "", "ban": [], "audience": "", "rules": ""})
    p[key] = value
    db[str(chat_id)] = p
    save(db)


def system_prompt(p: dict) -> str:
    return (
        "Ты копирайтер компании. Пиши на языке запроса, строго соблюдая бренд-гайд.\n"
        f"Тон бренда: {p['tone'] or 'не задан — нейтральный, дружелюбный'}\n"
        f"Целевая аудитория: {p['audience'] or 'не задана'}\n"
        f"Правила компании: {p['rules'] or 'нет'}\n"
        f"ЗАПРЕЩЁННЫЕ слова и фразы (никогда не использовать, в том числе в других формах): "
        f"{', '.join(p['ban']) or 'нет'}\n"
        "Выдай только готовый текст, без пояснений."
    )


def violations(text: str, ban: list[str]) -> list[str]:
    low = text.lower()
    return [w for w in ban if w.lower() in low]


async def ask(system: str, brief: str, extra: str = "") -> str:
    response = await client.aio.models.generate_content(
        model=MODEL,
        contents=brief + extra,
        config=types.GenerateContentConfig(
            system_instruction=system,
            max_output_tokens=1500,
        ),
    )

    return (response.text or "").strip()

async def generate(p: dict, brief: str) -> str:
    system = system_prompt(p)
    text = await ask(system, brief)
    bad = violations(text, p["ban"])
    if bad:  # одна попытка исправить
        text = await ask(
            system, brief,
            f"\n\nВ прошлом варианте были запрещённые слова: {', '.join(bad)}. "
            "Перепиши без них.",
        )
        bad = violations(text, p["ban"])
    if bad:
        text += f"\n\n⚠️ В тексте остались запрещённые слова: {', '.join(bad)}. Проверьте вручную."
    return text


HELP = (
    "Я пишу тексты в стиле вашего бренда.\n\n"
    "Настройка:\n"
    "/tone <тон бренда>\n"
    "/audience <целевая аудитория>\n"
    "/ban слово1, слово2, ...\n"
    "/rules <правила компании>\n"
    "/brand — показать настройки\n\n"
    "Затем просто пришлите задачу, например: «Пост для соцсетей про скидки на курсы»."
)


@dp.message(CommandStart())
@dp.message(Command("help"))
async def start(m: Message):
    await m.answer(HELP)


def arg(m: Message) -> str:
    parts = (m.text or "").split(maxsplit=1)
    return parts[1].strip() if len(parts) > 1 else ""


@dp.message(Command("tone"))
async def tone(m: Message):
    set_field(m.chat.id, "tone", arg(m))
    await m.answer("Тон сохранён.")


@dp.message(Command("audience"))
async def audience(m: Message):
    set_field(m.chat.id, "audience", arg(m))
    await m.answer("Аудитория сохранена.")


@dp.message(Command("rules"))
async def rules(m: Message):
    set_field(m.chat.id, "rules", arg(m))
    await m.answer("Правила сохранены.")


@dp.message(Command("ban"))
async def ban(m: Message):
    words = [w.strip() for w in arg(m).split(",") if w.strip()]
    set_field(m.chat.id, "ban", words)
    await m.answer(f"Запрещённых слов: {len(words)}.")


@dp.message(Command("brand"))
async def brand(m: Message):
    p = get_profile(m.chat.id)
    await m.answer(
        f"Тон: {p['tone'] or '—'}\nАудитория: {p['audience'] or '—'}\n"
        f"Запрет: {', '.join(p['ban']) or '—'}\nПравила: {p['rules'] or '—'}"
    )


@dp.message(F.text & ~F.text.startswith("/"))
async def write(m: Message):
    wait = await m.answer("Пишу…")
    try:
        text = await generate(get_profile(m.chat.id), m.text)
    except Exception as e:
        await wait.edit_text(f"Ошибка генерации: {e}")
        return
    await wait.delete()
    for i in range(0, len(text), 4000):
        await m.answer(text[i:i + 4000])


async def main():
    await dp.start_polling(Bot(TOKEN))


if __name__ == "__main__":
    asyncio.run(main())
