import json
import logging
import os
import random
import time

import vk_api
from vk_api.longpoll import VkEventType, VkLongPoll
from vk_api.utils import get_random_id

import config

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

# Параметры автопереподключения
RECONNECT_DELAY_START = 1.0    # первая пауза перед повтором, сек
RECONNECT_DELAY_MAX = 60.0     # максимальная пауза между попытками, сек
STABLE_CONNECTION_SECONDS = 60.0  # если связь держалась дольше — сбрасываем backoff

quiz_sessions = {}

characters = config.CHARACTERS
description = config.DESCRIPTIONS

questions = [
    {
        "question": "Если бы ты оказался в сложной жизненной ситуации, что бы ты сделал?",
        "options": ["А) Помощь всем, даже рискуя собой", "Б) Один докажу смелость, найду выход", "В) Положусь на смекалку и хитрость.", "Г) Защищу близких любой ценой.", "Д) Терпение и доброта в трудностях.", "Е) Преодолею страхи, несмотря на путь."],
        "targets": [
            [0],
            [1, 5],
            [2, 4],
            [2, 3, 4],
            [4],
            [5],
        ]
    },
    {
        "question": "Как бы ты выглядел?",
        "options": ["А) Могучий охотник с луком.", "Б) Храбрый мальчик с ножом.", "В) Отважный юноша с магией.", "Г) Решительная девушка в украшениях.", " Д) Добрая девочка с копьем.", "Е) Крепкий охотник, обретающий смелость."],
        "targets": [
            [0],
            [1],
            [2],
            [3],
            [4],
            [5],
        ]
    },
    {
        "question": "Что для тебя в жизни самое важное?",
        "options": ["А) Забота о народе, защита слабых.", "Б) Месть и обретение своего пути.", "В) Справедливость, помощь в беде.", "Г) Любовь, верность и близкие.", "Д) Терпение, находчивость и доброта.", "Е) Преодоление себя и мужество."],
        "targets": [
            [0],
            [1],
            [2, 3],
            [3],
            [4],
            [5],
        ]
    }
]

# Глобальные объекты VK. Создаются лениво при подключении,
# чтобы бот не падал на этапе импорта модуля.
vk_session = None
session = None
upload = None
longpoll = None
test_sessions = {}


def _close_connection():
    """Закрывает текущее соединение и сбрасывает глобальные объекты VK."""
    global vk_session, session, upload, longpoll

    if vk_session is not None:
        try:
            vk_session.session.close()
        except Exception:
            logger.debug("VK: ошибка при закрытии сессии", exc_info=True)

    vk_session = None
    session = None
    upload = None
    longpoll = None


def _connect():
    """Создаёт новое соединение с VK. При ошибке бросает исключение."""
    global vk_session, session, upload, longpoll

    _close_connection()
    vk_session = vk_api.VkApi(token=config.VK_API_KEY)
    session = vk_session.get_api()
    upload = vk_api.VkUpload(vk_session)
    longpoll = VkLongPoll(vk_session)
    logger.info("VK: соединение установлено")


def write_message(sender, output_message, attachment=None, keyboard=None):
    params = {
        "message": output_message,
        "user_id": sender,
        "random_id": get_random_id(),
    }
    atts = [a for a in (attachment or []) if a]
    if atts:
        params["attachment"] = ','.join(atts)
    if keyboard:
        params["keyboard"] = json.dumps(keyboard, ensure_ascii=False)

    try:
        vk_session.method("messages.send", params)
        return True
    except Exception as e:
        logger.error("VK: messages.send с вложением упал: %s", e)
        # Ретрай без картинки — пользователь хотя бы получит текст
        if atts:
            params.pop("attachment", None)
            try:
                vk_session.method("messages.send", params)
                return True
            except Exception as e2:
                logger.error("VK: повторная отправка тоже упала: %s", e2)
        return False


_attachment_cache = {}  # путь -> attachment-строка


def get_image(image_path):
    if image_path in _attachment_cache:
        return _attachment_cache[image_path]

    if not os.path.isfile(image_path):
        logger.error("VK: файл картинки не найден: %s", os.path.abspath(image_path))
        return ""

    try:
        upload_img = upload.photo_messages(photos=image_path)[0]
        att = 'photo{}_{}'.format(upload_img['owner_id'], upload_img['id'])
        _attachment_cache[image_path] = att
        return att
    except Exception as e:
        logger.error("VK: ошибка загрузки картинки %s: %s", image_path, e)
        return ""


def get_character_attachment(character_index):
    return get_image(config.IMAGE[character_index])


def get_options_keyboard(options):
    buttons = []
    for opt in options:
        label = opt[:40].strip()  # обрезаем и чистим пробелы
        buttons.append([{
            "action": {"type": "text", "label": label},
            "color": "primary"
        }])
    return {"one_time": False, "buttons": buttons}


def get_restart_keyboard():
    """Клавиатура с кнопкой перезапуска викторины."""
    return {
        "one_time": False,
        "buttons": [[{
            "action": {
                "type": "text",
                "label": "Начать заново"
            },
            "color": "positive"
        }]]
    }


def get_start_keyboard():
    """Главная клавиатура с кнопкой запуска теста"""
    return {
        "one_time": False,
        "buttons": [[{
            "action": {
                "type": "text",
                "label": "Начать тест"
            },
            "color": "primary"
        }]]
    }


def _handle_event(event):
    """Обрабатывает одно событие из longpoll."""
    if event.type != VkEventType.MESSAGE_NEW or not event.to_me or not event.text:
        return

    received_message = event.text.strip()
    sender_id = event.user_id

    # --- Запуск теста по кнопке или команде ---
    if received_message.lower() in ["старт", "начать тест", "пройти тест заново", "начать заново"]:
        test_sessions[sender_id] = {
            "scores": [0, 0, 0, 0, 0, 0],
            "current_question": 0
        }
        q = questions[0]
        keyboard = get_options_keyboard(q["options"])
        write_message(sender_id, f"Вопрос 1: {q['question']}", keyboard=keyboard)
        return

    # --- Команда досрочного выхода ---
    if received_message.lower() == "стоп" and sender_id in test_sessions:
        del test_sessions[sender_id]
        write_message(sender_id, "Тест прерван. Чтобы начать заново, нажми кнопку ниже.",
                      keyboard=get_start_keyboard())
        return

    if sender_id in test_sessions:
        session_data = test_sessions[sender_id]
        q_index = session_data["current_question"]
        q = questions[q_index]

        lower_options = [opt.lower().strip() for opt in q["options"]]
        clean_received = received_message.lower().strip()

        logger.debug("VK: вопрос %s, варианты: %s", q_index, lower_options)
        logger.debug("VK: получено: '%s'", clean_received)

        if clean_received not in lower_options:
            write_message(sender_id, "Пожалуйста, выберите вариант, используя кнопки ниже.")
            return

        selected_index = lower_options.index(received_message.lower())
        targets = q["targets"][selected_index]

        for idx in targets:
            session_data["scores"][idx] += 2

        session_data["current_question"] += 1

        if session_data["current_question"] < len(questions):
            next_q = questions[session_data["current_question"]]
            keyboard = get_options_keyboard(next_q["options"])
            write_message(sender_id,
                          f"Вопрос {session_data['current_question']+1}: {next_q['question']}",
                          keyboard=keyboard)
        else:
            scores = session_data["scores"]
            max_score = max(scores)
            best_indices = [i for i, s in enumerate(scores) if s == max_score]
            character_index = (random.choice(best_indices)
                               if len(best_indices) > 1 else best_indices[0])

            character_name = characters[character_index]

            # Подставляем ссылку в {link} (или «—», если пусто)
            link = config.FAIRY_TALE_LINKS[character_index].strip() or "—"
            description_character = description[character_index].format(link=link)

            attachment = get_character_attachment(character_index)
            attachments = [attachment] if attachment else []
            restart_keyboard = get_restart_keyboard()

            result_text = (f"Ты — {character_name}!\n\n"
                           f"{description_character}")

            write_message(sender_id, result_text,
                          attachment=attachments,
                          keyboard=restart_keyboard)
            del test_sessions[sender_id]
        return

    # --- Обычный режим (не в викторине) ---
    welcome_text = (
        "Привет! 👋\n\n"
        "Это викторина по героям северных сказок.\n"
        "Ответь на 3 вопроса и узнай, какой герой ты!\n\n"
        "Нажми «Начать тест», чтобы приступить 👇"
    )
    write_message(sender_id, welcome_text, keyboard=get_start_keyboard())


def vk_bot_main():
    """Запускает VK-бота и переподключается при любых сбоях сети/сервиса."""
    delay = RECONNECT_DELAY_START

    while True:
        connected_at = None
        try:
            _connect()
            connected_at = time.monotonic()

            for event in longpoll.listen():
                delay = RECONNECT_DELAY_START
                try:
                    _handle_event(event)
                except Exception:
                    # Одно «плохое» событие не должно ронять бота
                    logger.exception("VK: ошибка обработки события, событие пропущено")

        except KeyboardInterrupt:
            logger.info("VK: остановка")
            _close_connection()
            raise

        except Exception as err:
            logger.error(
                "VK: соединение потеряно (%s: %s). Повтор через %.1f с",
                type(err).__name__, err, delay,
            )
            _close_connection()

            # Если соединение держалось долго — начинаем backoff заново
            if connected_at is not None and time.monotonic() - connected_at >= STABLE_CONNECTION_SECONDS:
                delay = RECONNECT_DELAY_START

            time.sleep(delay)
            delay = min(delay * 2, RECONNECT_DELAY_MAX)


if __name__ == "__main__":
    vk_bot_main()
