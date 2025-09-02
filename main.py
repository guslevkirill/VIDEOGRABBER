import os
import tempfile
import logging
import re
import asyncio
from telegram import Update, ReplyKeyboardMarkup, ReplyKeyboardRemove
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes, ConversationHandler
import yt_dlp

# Настройка логирования
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# Токен вашего бота
BOT_TOKEN = "8417584146:AAFW_idPSOX-igPcJQyOiq7icJZCNQhp2OM"

# Состояния для ConversationHandler
CHOOSING_PLATFORM, WAITING_FOR_URL = range(2)


# Создаем клавиатуру
def get_main_keyboard():
    keyboard = [
        ['📷 Instagram', '📺 YouTube'],
        ['❓ Помощь']
    ]
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True)


# Кастомный класс для отслеживания прогресса
class ProgressLogger:
    def __init__(self, update, context, platform):
        self.update = update
        self.context = context
        self.platform = platform
        self.progress_message = None
        self.last_progress = 0

    async def hook(self, d):
        if d['status'] == 'downloading':
            # Получаем информацию о прогрессе
            total = d.get('total_bytes') or d.get('total_bytes_estimate')
            downloaded = d.get('downloaded_bytes', 0)

            if total and total > 0:
                percent = (downloaded / total) * 100
                speed = d.get('speed', 0)

                # Обновляем сообщение только если прогресс изменился значительно
                if percent - self.last_progress >= 5 or percent >= 95:
                    await self.update_progress_message(percent, downloaded, total, speed)
                    self.last_progress = percent

        elif d['status'] == 'finished':
            await self.update_progress_message(100, 0, 0, 0)
            await asyncio.sleep(1)  # Даем пользователю увидеть 100%

    async def update_progress_message(self, percent, downloaded, total, speed):
        """Обновляет сообщение о прогрессе"""
        progress_bar = self.create_progress_bar(percent)

        # Форматируем размеры файлов
        downloaded_str = self.format_size(downloaded)
        total_str = self.format_size(total)
        speed_str = self.format_size(speed) + "/s" if speed else "N/A"

        text = f"""
⏳ **Загрузка {self.platform.capitalize()} видео**

{progress_bar} {percent:.1f}%

📊 **Прогресс:** {downloaded_str} / {total_str}
🚀 **Скорость:** {speed_str}

_Обрабатываю видео..._
        """

        try:
            if self.progress_message:
                await self.progress_message.edit_text(text, parse_mode='Markdown')
            else:
                self.progress_message = await self.update.message.reply_text(text, parse_mode='Markdown')
        except Exception as e:
            logger.error(f"Error updating progress: {e}")

    def create_progress_bar(self, percent, length=10):
        """Создает текстовый progress bar"""
        filled_length = int(length * percent / 100)
        bar = '█' * filled_length + '░' * (length - filled_length)
        return f"[{bar}]"

    def format_size(self, size_bytes):
        """Форматирует размер в байтах в читаемый вид"""
        if not size_bytes:
            return "0 B"

        size_names = ["B", "KB", "MB", "GB"]
        i = 0
        while size_bytes >= 1024 and i < len(size_names) - 1:
            size_bytes /= 1024.0
            i += 1
        return f"{size_bytes:.1f} {size_names[i]}"


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик команды /start"""
    user = update.message.from_user
    welcome_text = f"""
👋 Привет, {user.first_name}!

Я бот для скачивания видео из социальных сетей. 
Выбери платформу, откуда хочешь скачать видео:
    """

    await update.message.reply_text(
        welcome_text,
        reply_markup=get_main_keyboard()
    )
    return CHOOSING_PLATFORM


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик команды помощи"""
    help_text = """
🤖 <b>Как пользоваться ботом:</b>

1. Выбери платформу (Instagram или YouTube)
2. Отправь ссылку на видео
3. Следи за прогрессом загрузки
4. Получи скачанное видео!

⚠️ <b>Ограничения:</b>
- Максимальная длительность: 15 минут
- Максимальный размер: 50MB
- Только публичные видео
    """
    await update.message.reply_text(help_text, parse_mode='HTML')


async def choose_platform(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик выбора платформы"""
    user_choice = update.message.text

    if user_choice == '📷 Instagram':
        context.user_data['platform'] = 'instagram'
        await update.message.reply_text(
            "📥 Отправь ссылку на Instagram видео/реелс\n\n"
            "Можно отправлять любые ссылки на посты Instagram:",
            reply_markup=ReplyKeyboardRemove()
        )
        return WAITING_FOR_URL

    elif user_choice == '📺 YouTube':
        context.user_data['platform'] = 'youtube'
        await update.message.reply_text(
            "📥 Отправь ссылку на YouTube видео\n\n"
            "Примеры:\n"
            "• https://www.youtube.com/watch?v=...\n"
            "• https://youtu.be/...",
            reply_markup=ReplyKeyboardRemove()
        )
        return WAITING_FOR_URL

    elif user_choice == '❓ Помощь':
        await help_command(update, context)
        return CHOOSING_PLATFORM

    else:
        await update.message.reply_text(
            "Пожалуйста, выбери платформу из кнопок ниже:",
            reply_markup=get_main_keyboard()
        )
        return CHOOSING_PLATFORM


async def handle_url(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик URL"""
    url = update.message.text.strip()
    platform = context.user_data.get('platform', 'unknown')

    # Для Instagram пропускаем любые ссылки на проверку yt-dlp
    if platform == 'instagram':
        if not url.startswith(('http://', 'https://')):
            await update.message.reply_text(
                "❌ Это не похоже на ссылку. Отправь корректную ссылку:",
                reply_markup=get_main_keyboard()
            )
            return CHOOSING_PLATFORM

    elif platform == 'youtube' and not is_youtube_url(url):
        await update.message.reply_text(
            "❌ Это не похоже на YouTube ссылку. Отправь корректную ссылку:",
            reply_markup=get_main_keyboard()
        )
        return CHOOSING_PLATFORM

    # Создаем логгер прогресса
    progress_logger = ProgressLogger(update, context, platform)

    try:
        if platform == 'instagram':
            success = await download_instagram_video(update, url, progress_logger)
        elif platform == 'youtube':
            success = await download_youtube_video(update, url, progress_logger)
        else:
            await update.message.reply_text("❌ Ошибка платформы")
            success = False

    except Exception as e:
        logger.error(f"Error: {e}")
        # Удаляем сообщение о прогрессе при ошибке
        if progress_logger.progress_message:
            try:
                await progress_logger.progress_message.delete()
            except:
                pass
        await update.message.reply_text("❌ Произошла ошибка при обработке")

    # Возвращаем к главному меню
    await update.message.reply_text(
        "Выбери платформу для следующего скачивания:",
        reply_markup=get_main_keyboard()
    )
    return CHOOSING_PLATFORM


async def download_youtube_video(update: Update, url: str, progress_logger: ProgressLogger) -> bool:
    """Скачивает YouTube видео"""
    ydl_opts = {
        'format': 'best[height<=720][filesize<50M]',
        'outtmpl': os.path.join(tempfile.gettempdir(), '%(title).100s.%(ext)s'),
        'quiet': True,
        'no_warnings': True,
        'max_filesize': 50 * 1024 * 1024,
        'progress_hooks': [progress_logger.hook],
    }

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)

            duration = info.get('duration', 0)
            if duration > 900:
                if progress_logger.progress_message:
                    await progress_logger.progress_message.edit_text("❌ Видео слишком длинное (максимум 15 минут)")
                return False

            filesize = info.get('filesize', 0) or info.get('filesize_approx', 0)
            if filesize > 50 * 1024 * 1024:
                if progress_logger.progress_message:
                    await progress_logger.progress_message.edit_text("❌ Видео слишком большое (максимум 50MB)")
                return False

            # Отправляем начальное сообщение о прогрессе
            await progress_logger.update_progress_message(0, 0, filesize, 0)

            info = ydl.extract_info(url, download=True)
            filename = ydl.prepare_filename(info)

            # Обновляем сообщение о завершении обработки
            if progress_logger.progress_message:
                await progress_logger.progress_message.edit_text("✅ Загрузка завершена! Отправляю видео...")

            with open(filename, 'rb') as video_file:
                await update.message.reply_video(
                    video=video_file,
                    caption="🎬 Вот твое YouTube видео!",
                    supports_streaming=True,
                    read_timeout=60,
                    write_timeout=60
                )

            if os.path.exists(filename):
                os.remove(filename)

            # Удаляем сообщение о прогрессе после успешной отправки
            if progress_logger.progress_message:
                await progress_logger.progress_message.delete()

            return True

    except yt_dlp.utils.DownloadError as e:
        error_msg = str(e)
        if progress_logger.progress_message:
            if "Private video" in error_msg:
                await progress_logger.progress_message.edit_text("❌ Это приватное видео")
            elif "Video unavailable" in error_msg:
                await progress_logger.progress_message.edit_text("❌ Видео недоступно")
            else:
                await progress_logger.progress_message.edit_text("❌ Ошибка при скачивании YouTube видео")
        logger.error(f"YouTube download error: {e}")
        return False

    except Exception as e:
        logger.error(f"YouTube download error: {e}")
        if progress_logger.progress_message:
            await progress_logger.progress_message.edit_text("❌ Ошибка при скачивании YouTube видео")
        return False


async def download_instagram_video(update: Update, url: str, progress_logger: ProgressLogger) -> bool:
    """Скачивает Instagram видео"""
    ydl_opts = {
        'format': 'best',
        'outtmpl': os.path.join(tempfile.gettempdir(), 'instagram_%(id)s.%(ext)s'),
        'quiet': True,
        'no_warnings': True,
        'max_filesize': 50 * 1024 * 1024,
        'progress_hooks': [progress_logger.hook],
    }

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)

            extractor = info.get('extractor', '').lower()
            if 'instagram' not in extractor:
                if progress_logger.progress_message:
                    await progress_logger.progress_message.edit_text("❌ yt-dlp не распознал ссылку как Instagram")
                return False

            duration = info.get('duration', 0)
            if duration > 900:
                if progress_logger.progress_message:
                    await progress_logger.progress_message.edit_text("❌ Видео слишком длинное (максимум 15 минут)")
                return False

            filesize = info.get('filesize', 0) or info.get('filesize_approx', 0)
            if filesize and filesize > 50 * 1024 * 1024:
                if progress_logger.progress_message:
                    await progress_logger.progress_message.edit_text("❌ Видео слишком большое (максимум 50MB)")
                return False

            # Отправляем начальное сообщение о прогрессе
            await progress_logger.update_progress_message(0, 0, filesize, 0)

            info = ydl.extract_info(url, download=True)
            filename = ydl.prepare_filename(info)

            if not os.path.exists(filename):
                if progress_logger.progress_message:
                    await progress_logger.progress_message.edit_text("❌ Не удалось скачать видео")
                return False

            # Обновляем сообщение о завершении обработки
            if progress_logger.progress_message:
                await progress_logger.progress_message.edit_text("✅ Загрузка завершена! Отправляю видео...")

            with open(filename, 'rb') as video_file:
                await update.message.reply_video(
                    video=video_file,
                    caption="🎬 Вот твое Instagram видео!",
                    supports_streaming=True,
                    read_timeout=60,
                    write_timeout=60
                )

            if os.path.exists(filename):
                os.remove(filename)

            # Удаляем сообщение о прогрессе после успешной отправки
            if progress_logger.progress_message:
                await progress_logger.progress_message.delete()

            return True

    except yt_dlp.utils.DownloadError as e:
        error_msg = str(e).lower()
        if progress_logger.progress_message:
            if "private" in error_msg or "login" in error_msg:
                await progress_logger.progress_message.edit_text("❌ Это приватный аккаунт или требуется авторизация")
            elif "unavailable" in error_msg or "not found" in error_msg:
                await progress_logger.progress_message.edit_text("❌ Видео недоступно или удалено")
            elif "url" in error_msg and "not supported" in error_msg:
                await progress_logger.progress_message.edit_text("❌ Этот тип ссылки не поддерживается")
            else:
                await progress_logger.progress_message.edit_text(f"❌ Ошибка при скачивании: {str(e)[:100]}...")
        logger.error(f"Instagram download error: {e}")
        return False

    except Exception as e:
        logger.error(f"Instagram download error: {e}")
        if progress_logger.progress_message:
            await progress_logger.progress_message.edit_text("❌ Ошибка при скачивании Instagram видео")
        return False


def is_youtube_url(url: str) -> bool:
    """Проверяет YouTube ссылку"""
    youtube_patterns = [
        r'(https?://)?(www\.)?(youtube|youtu)\.(com|be)/',
        r'youtube\.com/watch\?v=',
        r'youtu\.be/'
    ]
    return any(re.search(pattern, url, re.IGNORECASE) for pattern in youtube_patterns)


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Отмена операции"""
    await update.message.reply_text(
        'Операция отменена. Используйте /start для начала работы.',
        reply_markup=ReplyKeyboardRemove()
    )
    return ConversationHandler.END


async def error_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик ошибок"""
    logger.error(f"Update {update} caused error {context.error}")
    try:
        await update.message.reply_text(
            "❌ Произошла ошибка. Попробуйте еще раз.",
            reply_markup=get_main_keyboard()
        )
    except:
        pass
    return CHOOSING_PLATFORM


def main():
    """Запуск бота"""
    application = Application.builder().token(BOT_TOKEN).build()

    # Настраиваем ConversationHandler
    conv_handler = ConversationHandler(
        entry_points=[CommandHandler('start', start)],
        states={
            CHOOSING_PLATFORM: [
                MessageHandler(filters.Regex('^(📷 Instagram|📺 YouTube|❓ Помощь)$'), choose_platform)
            ],
            WAITING_FOR_URL: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, handle_url)
            ]
        },
        fallbacks=[CommandHandler('cancel', cancel)],
        allow_reentry=True
    )

    application.add_handler(conv_handler)
    application.add_error_handler(error_handler)

    # Запускаем бота
    print("Бот запущен...")
    application.run_polling()


if __name__ == "__main__":
    main()