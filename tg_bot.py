import asyncio
import logging
import random
import os
from aiogram import Bot, Dispatcher, types
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import ReplyKeyboardMarkup, KeyboardButton
from aiogram.utils.keyboard import ReplyKeyboardBuilder
import config


# Настройка логирования
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

# Параметры перезапуска polling
RECONNECT_DELAY_START = 1.0    # первая пауза перед повтором, сек
RECONNECT_DELAY_MAX = 60.0     # максимальная пауза между попытками, сек
STABLE_CONNECTION_SECONDS = 60.0  # если связь держалась дольше — сбрасываем backoff

# Инициализация бота и диспетчера
bot = Bot(token=config.TG_API_KEY)
storage = MemoryStorage()
dp = Dispatcher(storage=storage)

# Состояния FSM
class TestState(StatesGroup):
    waiting_for_answer = State()

# Вспомогательные функции
def get_character_photo(character_index):
    """Возвращает InputFile для фото персонажа"""
    photo_path = config.IMAGE[character_index]
    if os.path.exists(photo_path):
        return types.FSInputFile(photo_path)
    return None

def get_options_keyboard(options):
    """Клавиатура с вариантами ответов (Reply-кнопки)"""
    builder = ReplyKeyboardBuilder()
    for opt in options:
        builder.add(KeyboardButton(text=opt[:40]))
    builder.adjust(2)  # по 2 кнопки в ряд
    return builder.as_markup(resize_keyboard=True)

def get_start_keyboard():
    """Главная клавиатура с кнопкой 'Начать тест'"""
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="Начать тест")]],
        resize_keyboard=True
    )

def get_restart_keyboard():
    """Клавиатура с кнопкой 'Пройти тест заново'"""
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="Пройти тест заново")]],
        resize_keyboard=True
    )

# Обработчики
@dp.message(Command("start"))
async def cmd_start(message: types.Message, state: FSMContext):
    """Команда /start"""
    await state.clear()
    await message.answer(
        "Привет! Я бот-тест. Нажми кнопку, чтобы узнать, кто ты из персонажей сказок.",
        reply_markup=get_start_keyboard()
    )

@dp.message(lambda msg: msg.text in ["Начать тест", "Пройти тест заново"])
async def start_test(message: types.Message, state: FSMContext):
    """Запуск теста (по кнопке)"""
    await state.set_state(TestState.waiting_for_answer)
    await state.update_data(
        current_question=0,
        scores=[0] * len(config.CHARACTERS)
    )
    await ask_question(message, state)

async def ask_question(message: types.Message, state: FSMContext):
    """Отправляет текущий вопрос"""
    data = await state.get_data()
    q_index = data.get("current_question", 0)
    if q_index >= len(config.QUESTIONS):
        await finish_test(message, state)
        return

    q = config.QUESTIONS[q_index]
    text = f"Вопрос {q_index + 1}: {q['question']}"
    keyboard = get_options_keyboard(q["options"])
    await message.answer(text, reply_markup=keyboard)

async def finish_test(message: types.Message, state: FSMContext):
    """Завершает тест и отправляет результат"""
    data = await state.get_data()
    scores = data.get("scores", [0] * len(config.CHARACTERS))
    max_score = max(scores)
    best_indices = [i for i, s in enumerate(scores) if s == max_score]
    character_index = random.choice(best_indices) if len(best_indices) > 1 else best_indices[0]
    character_name = config.CHARACTERS[character_index]
    character_description = config.DESCRIPTIONS[character_index]
    result_text = (
        f"Ты — {character_name}!\n"
        f"{character_description}"
    )

    photo = get_character_photo(character_index)
    if photo:
        await message.answer_photo(
            photo=photo,
            caption=result_text,
            reply_markup=get_restart_keyboard()
        )
    else:
        await message.answer(result_text, reply_markup=get_restart_keyboard())

    await state.clear()

@dp.message(TestState.waiting_for_answer)
async def handle_answer(message: types.Message, state: FSMContext):
    """Обработка ответов на вопросы"""
    user_text = message.text.strip()
    data = await state.get_data()
    q_index = data.get("current_question", 0)
    scores = data.get("scores", [0] * len(config.CHARACTERS))

    if q_index >= len(config.QUESTIONS):
        await finish_test(message, state)
        return

    q = config.QUESTIONS[q_index]
    options_lower = [opt.lower().strip() for opt in q["options"]]
    answer_lower = user_text.lower().strip()

    if answer_lower not in options_lower:
        await message.answer("Пожалуйста, выберите вариант, используя кнопки ниже.")
        return

    selected_index = options_lower.index(answer_lower)
    targets = q["targets"][selected_index]

    for idx in targets:
        if 0 <= idx < len(scores):
            scores[idx] += 2
        else:
            logger.warning(f"Неверный индекс {idx} в вопросе {q_index}")

    await state.update_data(
        current_question=q_index + 1,
        scores=scores
    )
    await ask_question(message, state)

@dp.message()
async def default_handler(message: types.Message, state: FSMContext):
    """Обработка сообщений вне теста"""
    current_state = await state.get_state()
    if current_state is None:
        await message.answer(
            "Я не понимаю. Нажми кнопку для начала теста.",
            reply_markup=get_start_keyboard()
        )

# Запуск
async def main():
    """Запускает polling и перезапускает его при любых сбоях сети/сервиса."""
    global bot

    loop = asyncio.get_running_loop()
    delay = RECONNECT_DELAY_START

    while True:
        connected_at = None
        try:
            # Вебхук удаляем «мягко»: если Telegram недоступен,
            # это не должно мешать запуску polling.
            try:
                await bot.delete_webhook(drop_pending_updates=True)
            except Exception as err:
                logger.warning(
                    "Telegram: не удалось удалить вебхук (%s: %s), продолжаем",
                    type(err).__name__, err,
                )

            logger.info("Запуск бота...")
            connected_at = loop.time()
            await dp.start_polling(bot)

            # start_polling штатно возвращается только при остановке
            logger.info("Telegram: polling остановлен")
            await bot.session.close()
            return

        except asyncio.CancelledError:
            raise

        except Exception as err:
            logger.error(
                "Telegram: сбой polling (%s: %s). Повтор через %.1f с",
                type(err).__name__, err, delay,
            )

            # Пересоздаём бота, чтобы получить чистую HTTP-сессию
            try:
                await bot.session.close()
            except Exception:
                logger.debug("Telegram: ошибка при закрытии сессии", exc_info=True)
            bot = Bot(token=config.TG_API_KEY)

            # Если polling работал долго — начинаем backoff заново
            if connected_at is not None and loop.time() - connected_at >= STABLE_CONNECTION_SECONDS:
                delay = RECONNECT_DELAY_START

            await asyncio.sleep(delay)
            delay = min(delay * 2, RECONNECT_DELAY_MAX)

if __name__ == "__main__":
    asyncio.run(main())