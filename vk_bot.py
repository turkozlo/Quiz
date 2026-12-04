import vk_api
from vk_api.longpoll import VkLongPoll, VkEventType
from vk_api.utils import get_random_id
import json
import random
import config
from vk_api.longpoll import VkLongPoll

# Указываем wait=25 (рекомендация VK)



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
        print(f"[ERROR] messages.send с вложением упал: {e}")
        # Ретрай без картинки — пользователь хотя бы получит текст
        if atts:
            params.pop("attachment", None)
            try:
                vk_session.method("messages.send", params)
                return True
            except Exception as e2:
                print(f"[ERROR] Повторная отправка тоже упала: {e2}")
        return False


import os

_attachment_cache = {}  # путь -> attachment-строка

def get_image(image_path):
    if image_path in _attachment_cache:
        return _attachment_cache[image_path]

    if not os.path.isfile(image_path):
        print(f"[ERROR] Файл картинки не найден: {os.path.abspath(image_path)}")
        return ""

    try:
        upload_img = upload.photo_messages(photos=image_path)[0]
        att = 'photo{}_{}'.format(upload_img['owner_id'], upload_img['id'])
        _attachment_cache[image_path] = att
        return att
    except Exception as e:
        print(f"[ERROR] Ошибка загрузки картинки {image_path}: {e}")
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

vk_session = vk_api.VkApi(token=config.VK_API_KEY)
session = vk_session.get_api()
longpoll = VkLongPoll(vk_session)
#longpoll = VkLongPoll(vk_session, wait=25)
upload = vk_api.VkUpload(vk_session)
test_sessions = {}

def vk_bot_main():


    for event in longpoll.listen():
        if event.type == VkEventType.MESSAGE_NEW and event.to_me and event.text:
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
                continue

            # --- Команда досрочного выхода ---
            if received_message.lower() == "стоп" and sender_id in test_sessions:
                del test_sessions[sender_id]
                write_message(sender_id, "Тест прерван. Чтобы начать заново, нажми кнопку ниже.",
                              keyboard=get_start_keyboard())
                continue

            if sender_id in test_sessions:
                session_data = test_sessions[sender_id]
                q_index = session_data["current_question"]
                q = questions[q_index]

                lower_options = [opt.lower().strip() for opt in q["options"]]
                clean_received = received_message.lower().strip()

                print(f"[DEBUG] Вопрос {q_index}, варианты: {lower_options}")
                print(f"[DEBUG] Получено: '{clean_received}'")

                if clean_received not in lower_options:
                    write_message(sender_id, "Пожалуйста, выберите вариант, используя кнопки ниже.")
                    continue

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

            else:
                    # --- Обычный режим (не в викторине) ---
                    welcome_text = (
                        "Привет! 👋\n\n"
                        "Это викторина по героям северных сказок.\n"
                        "Ответь на 3 вопроса и узнай, какой герой ты!\n\n"
                        "Нажми «Начать тест», чтобы приступить 👇"
                    )
                    write_message(sender_id, welcome_text, keyboard=get_start_keyboard())

if __name__ == "__main__":
    vk_bot_main()