# Чужой код в проекте

Перенесено или адаптировано из репозиториев под лицензией MIT. Тексты лицензий ниже.

| Откуда | Что | Где у нас |
|---|---|---|
| [Davidsedaliana/tg-lead-radar](https://github.com/Davidsedaliana/tg-lead-radar) | парсер t.me/s, опрос истории через Telethon, фильтр по основам слов, хэш-дедуп, приёмы промпта, eval | `collectors/telegram_web.py`, `collectors/telegram_user.py`, `pipeline/prefilter.py`, `pipeline/dedup.py`, `pipeline/classifier.py`, `evaluate.py`, `sources_seed.py` |
| [pica105/work-parser](https://github.com/pica105/work-parser) | список Telegram-каналов, словари ключевых и стоп-слов, разбор цен | `sources_seed.py`, `pipeline/prefilter.py`, `pipeline/budget.py` |

Репозитории без лицензии (или без файла LICENSE) изучены с разрешения владельца проекта; код из них
не копировался, идеи реализованы заново:

| Откуда | Идея | Где у нас |
|---|---|---|
| alwawista/freelance-order-catcher | узкие рубрики FL.ru и Kwork, число откликов как мера конкуренции | `sources_seed.py`, `collectors/exchanges.py`, `pipeline/scoring.py` |
| zzzimbur/freelance-monitor-bot | оценки 👍/👎 как примеры для модели | `pipeline/classifier.py`, `pipeline/process.py` |
| Voranthis/nexio-freelance-bot | обход упоминаний каналов, число подписчиков из t.me/s | `discovery.py` |
| kaliganov/telegram-agent | поиск чатов по темам через аккаунт, очередь «найдено → одобрено» | `discovery.py` |
| AdamParadiseGr/tg-lead-parser-public | двухступенчатый отбор: слова, затем модель | `pipeline/` |
| wibesite/telegram-job-aggregator | единый интерфейс сборщиков | `collectors/` |

Зависимость: [comol/Humanizer_RU](https://github.com/comol/Humanizer_RU) (MIT, © 2026 comol) — линтер
читаемости и инструкция редактора (`build_brief`) для черновиков откликов (`replies.py`). Ставится
пакетом из git, код в репозиторий не копировался.

## tg-lead-radar

```
MIT License

Copyright (c) 2026 David Tirayan

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## work-parser

```
MIT License

Copyright (c) 2026 pica105

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.```
