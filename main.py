from vk_bot import vk_bot_main
from tg_bot import main as tg_bot_main
import asyncio

from multiprocessing import Process
import sys

def run_vk():
    #Запуск VK бота
    vk_bot_main()

def run_tg():
    #Запуск Telegram бота
    asyncio.run(tg_bot_main())
    # tg_bot_main()


if __name__ == "__main__":
    p1 = Process(target=run_vk, name="VK Bot")
    p2 = Process(target=run_tg, name="Telegram Bot")

    p1.start()
    p2.start()

    print("Боты запущены. Нажмите Ctrl+C для остановки.")

    try:
        p1.join()
        p2.join()
    except KeyboardInterrupt:
        print("\nОстановка ботов...")
        p1.terminate()
        p2.terminate()
        p1.join()
        p2.join()
        sys.exit(0)