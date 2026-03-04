import json
import time
import logging
import os
from datetime import datetime
from pathlib import Path
from typing import List, Dict, Set, Optional
from urllib.parse import urljoin

from requests_html import HTMLSession
from bs4 import BeautifulSoup
from fake_useragent import UserAgent

# ====================== ОТКЛЮЧЕНИЕ CHROMIUM ======================
# Отключаем автоматическую загрузку Chromium (чтобы избежать ошибок)
os.environ['PYPPETEER_SKIP_CHROMIUM_DOWNLOAD'] = '1'

# Флаг для полного отключения рендеринга JavaScript
DISABLE_RENDER = True  # True - не пытаться выполнять JS, False - пробовать с JS

# ====================== НАСТРОЙКА ЛОГИРОВАНИЯ ======================
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    datefmt='%H:%M:%S'
)
logger = logging.getLogger(__name__)

# ====================== КОНФИГУРАЦИЯ ======================
class Config:
    """Конфигурация проекта"""
    
    # URL для парсинга
    BASE_URL = 'https://habr.com'
    ARTICLES_URL = urljoin(BASE_URL, '/ru/articles/')
    
    # КЛЮЧЕВЫЕ СЛОВА ДЛЯ ПОИСКА (можно легко менять)
    KEYWORDS: Set[str] = {
        'дизайн', 'design',
        'фото', 'photo', 'photography',
        'web', 'веб', 'frontend', 'front-end',
        'python', 'питон',
        'javascript', 'js', 'java script',
        'ai', 'ии', 'нейросети', 'нейронные сети',
        'data science', 'данные',
        'backend', 'бэкенд'
    }
    
    # НАСТРОЙКИ ПАРСИНГА
    DELAY = 1.5  # задержка между запросами (вежливый парсинг)
    TIMEOUT = 30  # таймаут запроса
    MAX_ARTICLES = 15  # максимум статей для анализа
    RENDER_WAIT = 2  # время ожидания рендера JS (не используется при DISABLE_RENDER=True)
    
    # СЕЛЕКТОРЫ ДЛЯ ПАРСИНГА
    SELECTORS = {
        # Селекторы для списка статей
        'article': 'article.tm-articles-list__item',
        'title_link': 'h2 a.tm-title__link',
        'title': 'h2 a span',
        'date': 'time',
        'preview': 'div.tm-article-body__preview',
        
        # Селекторы для полного текста статьи (разные варианты)
        'full_text': [
            'div.tm-article-body',
            'div.article__body',
            'div.post__body',
            'div.content__body'
        ]
    }


class HabrDeepSearch:
    """
    Класс для поиска статей на Хабре по ключевым словам
    Использует комбинацию requests-html и BeautifulSoup
    """
    
    def __init__(self):
        """Инициализация поисковика"""
        self.session = HTMLSession()
        self.ua = UserAgent()
        self.results: List[Dict] = []
        self.stats = {
            'articles_processed': 0,
            'preview_matches': 0,
            'full_text_matches': 0,
            'errors': 0
        }
        
        # Создаем папку для результатов
        Path("results").mkdir(exist_ok=True)
        
    def _get_headers(self) -> Dict:
        """Генерирует случайный User-Agent для избегания блокировок"""
        return {
            'User-Agent': self.ua.random,
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
            'Accept-Language': 'ru-RU,ru;q=0.8,en-US;q=0.5,en;q=0.3',
            'Connection': 'keep-alive',
            'Upgrade-Insecure-Requests': '1',
        }
    
    def _check_keywords(self, text: str) -> Set[str]:
        """
        Проверяет наличие ключевых слов в тексте
        Возвращает множество найденных слов
        """
        if not text:
            return set()
        
        text_lower = text.lower()
        found = set()
        
        for keyword in Config.KEYWORDS:
            if keyword.lower() in text_lower:
                found.add(keyword)
        
        return found
    
    def _extract_date(self, date_element) -> str:
        """Извлекает и форматирует дату публикации"""
        try:
            if date_element:
                # Пробуем получить дату из атрибута datetime
                datetime_str = date_element.attrs.get('datetime', '')
                if datetime_str:
                    # Обрезаем время, оставляем только дату
                    return datetime_str[:10]
                
                # Если нет datetime, пробуем получить текст
                date_text = date_element.text.strip()
                if date_text:
                    return date_text
        except Exception as e:
            logger.debug(f"Ошибка парсинга даты: {e}")
        
        return datetime.now().strftime('%Y-%m-%d')
    
    def get_article_full_text(self, article_url: str) -> str:
        """
        Получает полный текст статьи с помощью BeautifulSoup
        Возвращает текст статьи или пустую строку в случае ошибки
        """
        try:
            # Вежливая задержка
            time.sleep(Config.DELAY)
            
            logger.info(f"📥 Загрузка полного текста: {article_url}")
            
            # Получаем страницу статьи
            response = self.session.get(
                article_url,
                headers=self._get_headers(),
                timeout=Config.TIMEOUT
            )
            
            # Пытаемся выполнить рендеринг JS только если не отключено
            if not DISABLE_RENDER:
                try:
                    response.html.render(timeout=Config.TIMEOUT, sleep=Config.RENDER_WAIT)
                except Exception as e:
                    logger.debug(f"Рендеринг JS не удался (не критично): {e}")
            
            # Используем BeautifulSoup для сложного парсинга
            soup = BeautifulSoup(response.html.html, 'lxml')
            
            # Ищем тело статьи по разным селекторам
            article_body = None
            for selector in Config.SELECTORS['full_text']:
                article_body = soup.select_one(selector)
                if article_body:
                    logger.debug(f"Найдено тело статьи по селектору: {selector}")
                    break
            
            if not article_body:
                # Пробуем найти любой div с текстом статьи
                article_body = soup.find('div', class_=lambda x: x and 'body' in x.lower())
            
            if article_body:
                # Получаем текст и очищаем его
                text = article_body.get_text(separator=' ', strip=True)
                # Удаляем лишние пробелы
                text = ' '.join(text.split())
                return text
            
            logger.warning(f"Не удалось найти тело статьи: {article_url}")
            return ""
            
        except Exception as e:
            logger.error(f"Ошибка при загрузке статьи {article_url}: {e}")
            self.stats['errors'] += 1
            return ""
    
    def find_articles(self) -> List[Dict]:
        """
        Основной метод поиска статей
        Проходит по всем статьям на главной странице и анализирует их
        """
        logger.info("=" * 60)
        logger.info("🔍 HABRDEEPSEARCH - ПОИСК СТАТЕЙ ПО КЛЮЧЕВЫМ СЛОВАМ")
        logger.info("=" * 60)
        logger.info(f"📋 Ключевые слова ({len(Config.KEYWORDS)}): {', '.join(sorted(list(Config.KEYWORDS))[:10])}...")
        logger.info(f"📊 Максимум статей для анализа: {Config.MAX_ARTICLES}")
        logger.info(f"⚙️ Рендеринг JavaScript: {'ОТКЛЮЧЕН' if DISABLE_RENDER else 'ВКЛЮЧЕН'}")
        logger.info("=" * 60)
        
        try:
            # Загружаем главную страницу со списком статей
            logger.info(f"📡 Загрузка страницы: {Config.ARTICLES_URL}")
            
            response = self.session.get(
                Config.ARTICLES_URL,
                headers=self._get_headers(),
                timeout=Config.TIMEOUT
            )
            
            # Пытаемся выполнить рендеринг только если не отключено
            if not DISABLE_RENDER:
                logger.info("⚙️ Попытка рендеринга JavaScript...")
                try:
                    response.html.render(timeout=Config.TIMEOUT, sleep=Config.RENDER_WAIT)
                    logger.info("✅ JavaScript успешно выполнен")
                except Exception as e:
                    logger.warning(f"⚠️ Рендеринг JavaScript не удался: {e}")
                    logger.warning("Продолжаем без JS - основные статьи доступны")
            else:
                logger.info("⏭️ Рендеринг JavaScript отключен, работаем со статическим HTML")
            
            # Используем requests-html для поиска статей
            articles = response.html.find(Config.SELECTORS['article'])
            logger.info(f"✅ Найдено статей на странице: {len(articles)}")
            
            # Ограничиваем количество статей для анализа
            articles = articles[:Config.MAX_ARTICLES]
            logger.info(f"📊 Будет обработано: {len(articles)} статей")
            logger.info("=" * 60)
            
            # Обрабатываем каждую статью
            for idx, article in enumerate(articles, 1):
                self.stats['articles_processed'] += 1
                logger.info(f"\n[{idx}/{len(articles)}] Обработка статьи...")
                
                try:
                    # Извлекаем заголовок
                    title_elem = article.find(Config.SELECTORS['title_link'], first=True)
                    if not title_elem:
                        # Пробуем найти просто h2
                        title_elem = article.find('h2', first=True)
                    
                    if not title_elem:
                        logger.warning("Не найден заголовок статьи, пропускаем")
                        continue
                    
                    # Получаем заголовок
                    title = title_elem.text.strip()
                    
                    # Получаем ссылку
                    link = title_elem.attrs.get('href', '')
                    if not link:
                        # Пробуем найти ссылку внутри заголовка
                        a_tag = title_elem.find('a')
                        if a_tag:
                            link = a_tag.attrs.get('href', '')
                    
                    if not link.startswith('http'):
                        link = urljoin(Config.BASE_URL, link)
                    
                    # Извлекаем дату
                    date_elem = article.find(Config.SELECTORS['date'], first=True)
                    date = self._extract_date(date_elem)
                    
                    # Получаем preview-текст (используем весь текст статьи из списка)
                    preview_text = article.text
                    
                    # Проверяем preview на наличие ключевых слов (быстрый поиск)
                    preview_keywords = self._check_keywords(preview_text)
                    
                    if preview_keywords:
                        self.stats['preview_matches'] += 1
                        logger.info(f"✨ Найдены ключевые слова в preview: {', '.join(preview_keywords)}")
                        
                        # Получаем полный текст статьи
                        full_text = self.get_article_full_text(link)
                        
                        if full_text:
                            # Проверяем полный текст
                            full_text_keywords = self._check_keywords(full_text)
                            
                            if full_text_keywords:
                                self.stats['full_text_matches'] += 1
                                
                                # Создаем запись о найденной статье
                                result = {
                                    'date': date,
                                    'title': title,
                                    'link': link,
                                    'preview_keywords': sorted(list(preview_keywords)),
                                    'full_text_keywords': sorted(list(full_text_keywords)),
                                    'found_in_full_text': True,
                                    'preview_excerpt': preview_text[:200] + "..." if len(preview_text) > 200 else preview_text
                                }
                                
                                self.results.append(result)
                                
                                # Выводим результат
                                self._print_article_result(result)
                            else:
                                logger.info("⚠️ В полном тексте ключевые слова не подтвердились")
                        else:
                            logger.warning("⚠️ Не удалось получить полный текст статьи")
                    else:
                        logger.info("➖ Ключевые слова в preview не найдены")
                        
                except Exception as e:
                    logger.error(f"Ошибка при обработке статьи: {e}")
                    self.stats['errors'] += 1
                    continue
            
            return self.results
            
        except Exception as e:
            logger.error(f"Критическая ошибка: {e}")
            return []
    
    def _print_article_result(self, article: Dict):
        """Красивый вывод найденной статьи"""
        print("\n" + "✅" * 40)
        print(f"📅 ДАТА:      {article['date']}")
        print(f"📌 ЗАГОЛОВОК: {article['title']}")
        print(f"🔗 ССЫЛКА:    {article['link']}")
        print(f"🔑 PREVIEW:   {', '.join(article['preview_keywords'])}")
        print(f"📖 ПОЛНЫЙ:    {', '.join(article['full_text_keywords'])}")
        print("✅" * 40)
    
    def save_results(self, filename: str = "results/search_results.json"):
        """Сохраняет результаты поиска в JSON файл"""
        try:
            output = {
                'search_info': {
                    'timestamp': datetime.now().isoformat(),
                    'keywords': sorted(list(Config.KEYWORDS)),
                    'stats': self.stats,
                    'config': {
                        'delay': Config.DELAY,
                        'max_articles': Config.MAX_ARTICLES,
                        'render_enabled': not DISABLE_RENDER,
                        'url': Config.ARTICLES_URL
                    }
                },
                'articles': self.results
            }
            
            with open(filename, 'w', encoding='utf-8') as f:
                json.dump(output, f, ensure_ascii=False, indent=2)
            
            logger.info(f"💾 Результаты сохранены в {filename}")
            
        except Exception as e:
            logger.error(f"Ошибка сохранения результатов: {e}")
    
    def print_summary(self):
        """Выводит итоговую статистику"""
        print("\n" + "=" * 60)
        print("📊 ИТОГОВАЯ СТАТИСТИКА")
        print("=" * 60)
        print(f"📑 Всего обработано статей: {self.stats['articles_processed']}")
        print(f"✨ Найдено совпадений в preview: {self.stats['preview_matches']}")
        print(f"✅ Подтверждено полным текстом: {self.stats['full_text_matches']}")
        print(f"❌ Ошибок при загрузке: {self.stats['errors']}")
        print(f"📋 Результатов сохранено: {len(self.results)}")
        
        if self.results:
            print("\n📋 НАЙДЕННЫЕ СТАТЬИ:")
            for i, article in enumerate(self.results, 1):
                print(f"\n{i}. {article['date']}")
                print(f"   {article['title']}")
                print(f"   {article['link']}")
                print(f"   Ключевые слова: {', '.join(article['full_text_keywords'])}")
        
        print("=" * 60)


def main():
    """Главная функция программы"""
    
    print("\n" + "🚀" * 30)
    print("🚀 HABRDEEPSEARCH - ЗАПУСК ПОИСКА")
    print("🚀" * 30 + "\n")
    
    # Создаем экземпляр поисковика
    searcher = HabrDeepSearch()
    
    try:
        # Запускаем поиск
        start_time = time.time()
        searcher.find_articles()
        elapsed_time = time.time() - start_time
        
        # Выводим статистику
        searcher.print_summary()
        print(f"\n⏱ Время выполнения: {elapsed_time:.2f} секунд")
        
        # Сохраняем результаты
        searcher.save_results()
        
    except KeyboardInterrupt:
        print("\n\n⚠️ Поиск прерван пользователем")
        searcher.print_summary()
        searcher.save_results("results/interrupted_results.json")
        
    except Exception as e:
        logger.error(f"Неожиданная ошибка: {e}")
        searcher.print_summary()
    
    print("\n👋 Работа программы завершена")


if __name__ == "__main__":
    main()