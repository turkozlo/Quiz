import asyncio
import logging
import time
from multiprocessing import Process

from tg_bot import main as tg_bot_main
from vk_bot import vk_bot_main

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(processName)s] %(levelname)s %(name)s: %(message)s",
    force=True,
)
logger = logging.getLogger(__name__)

# Параметры перезапуска дочерних процессов
RESTART_DELAY_START = 1.0    # первая пауза перед перезапуском, сек
RESTART_DELAY_MAX = 60.0     # максимальная пауза между перезапусками, сек
STABLE_RUNTIME_SECONDS = 60.0  # если процесс жил дольше — сбрасываем backoff


def run_vk():
    # Запуск VK бота
    vk_bot_main()


def run_tg():
    # Запуск Telegram бота
    asyncio.run(tg_bot_main())


BOTS = {
    "VK Bot": run_vk,
    "Telegram Bot": run_tg,
}


def _start_process(name, target):
    process = Process(target=target, name=name)
    process.start()
    logger.info("%s запущен (pid=%s)", name, process.pid)
    return process


def main():
    processes = {}
    started_at = {}
    restart_at = {}
    delays = {name: RESTART_DELAY_START for name in BOTS}

    for name, target in BOTS.items():
        processes[name] = _start_process(name, target)
        started_at[name] = time.monotonic()

    logger.info("Боты запущены. Нажмите Ctrl+C для остановки.")

    try:
        while True:
            now = time.monotonic()

            for name, target in BOTS.items():
                process = processes[name]
                if process.is_alive():
                    continue

                # Процесс только что упал — планируем перезапуск
                if name not in restart_at:
                    logger.error(
                        "%s завершился (код %s). Перезапуск через %.1f с",
                        name, process.exitcode, delays[name],
                    )
                    restart_at[name] = now + delays[name]
                    continue

                if now >= restart_at[name]:
                    runtime = now - started_at[name]
                    process.join()
                    processes[name] = _start_process(name, target)
                    started_at[name] = time.monotonic()
                    del restart_at[name]

                    if runtime >= STABLE_RUNTIME_SECONDS:
                        delays[name] = RESTART_DELAY_START
                    else:
                        delays[name] = min(delays[name] * 2, RESTART_DELAY_MAX)

            time.sleep(1)

    except KeyboardInterrupt:
        logger.info("Остановка ботов...")

    finally:
        for process in processes.values():
            if process.is_alive():
                process.terminate()

        for name, process in processes.items():
            process.join(timeout=5)
            if process.is_alive():
                logger.warning("%s не остановился за 5 с, принудительное завершение", name)
                process.kill()
                process.join()

        logger.info("Боты остановлены")


if __name__ == "__main__":
    main()
