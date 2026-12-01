# Запуск Lead Radar на сервере (Ubuntu), с нуля

Команды — по одной, от root. Всё, что в `<угловых скобках>`, замените своим.

## 1. Обновить систему и поставить Docker

```bash
apt update && apt upgrade -y
```
```bash
apt install -y git curl nano docker.io docker-compose-v2
```
```bash
systemctl enable --now docker
```
Проверка — обе команды должны вывести версию:
```bash
docker --version
```
```bash
docker compose version
```

## 2. Доступ к закрытому репозиторию (deploy key)

```bash
ssh-keygen -t ed25519 -f ~/.ssh/lead_radar -N "" -C "lead-radar-server"
```
```bash
cat ~/.ssh/lead_radar.pub
```
Скопируйте выведенную строку целиком → GitHub → репозиторий **AI-Search-Offer** → **Settings → Deploy keys →
Add deploy key** → вставьте, галочку «Allow write access» не ставьте → **Add key**.

```bash
printf 'Host github.com\n  IdentityFile ~/.ssh/lead_radar\n  IdentitiesOnly yes\n' >> ~/.ssh/config
```
```bash
git clone git@github.com:anadeptby-debug/AI-Search-Offer.git /opt/lead-radar
```
На вопрос «Are you sure you want to continue connecting» ответьте `yes`.

```bash
cd /opt/lead-radar
```

## 3. Настройки (.env)

```bash
cp .env.example .env
```
```bash
openssl rand -hex 32
```
Скопируйте выведенную строку — это `SECRET_KEY`. Откройте файл:
```bash
nano .env
```
Заполните (сохранить — `Ctrl+O`, Enter; выйти — `Ctrl+X`):

| Строка | Что вписать |
|---|---|
| `OPENROUTER_API_KEY` | ключ с [openrouter.ai/settings/keys](https://openrouter.ai/settings/keys) |
| `BOT_TOKEN` | токен бота уведомлений из @BotFather (не бота портфолио и не демо-ботов) |
| `NOTIFY_CHAT_ID` | ваш числовой id — у [@userinfobot](https://t.me/userinfobot) |
| `ADMIN_PASSWORD` | пароль для веб-панели |
| `SECRET_KEY` | строка из `openssl rand -hex 32` |
| `TG_API_ID`, `TG_API_HASH` | [my.telegram.org](https://my.telegram.org) → API development tools |

Остальное можно не трогать. Напишите своему боту уведомлений `/start` в Telegram — иначе он не сможет вам писать.

## 4. Сборка и вход в Telegram-аккаунт

```bash
mkdir -p data
```
```bash
docker compose build
```
Первая сборка — 3–5 минут.

```bash
docker compose run --rm radar lead-radar login
```
Введите телефон в формате `+79991234567`, затем код, который придёт в Telegram (не в СМС), и облачный пароль,
если он включён. В конце будет «Вошли как …». Сессия сохранится в папке `data/` — её не удаляйте и никому не отдавайте.

## 5. Первый запуск и проверка источников

```bash
docker compose run --rm radar lead-radar check
```
Таблица: сколько постов собрано и сколько заказов найдено в каждом источнике. Ошибки в последней колонке у части
каналов — это нормально (канал закрыт или пуст).

## 6. Вступить в каналы и чаты (по 10 в сутки)

```bash
docker compose run --rm radar lead-radar join
```
Займёт 10–20 минут (паузы между вступлениями — защита аккаунта). Завтра повторите — вступит в остальные.

## 7. Запустить насовсем

```bash
docker compose up -d
```
```bash
docker compose ps
```
Должны быть `db`, `radar`, `web` в состоянии `Up`. Через пару минут в бот начнут приходить свежие заказы.
Посмотреть, что делает радар (выйти — `Ctrl+C`, радар продолжит работать):
```bash
docker compose logs -f radar
```

## 8. Открыть панель

Панель слушает только сам сервер (так безопаснее). Открыть её со своего компьютера — через SSH-туннель.
На **своём компьютере** (Windows: PowerShell, macOS: Терминал):
```bash
ssh -L 8000:127.0.0.1:8000 root@<IP сервера>
```
Пока это окно открыто, панель доступна по адресу http://localhost:8000 (логин — пароль из `ADMIN_PASSWORD`).

По желанию — постоянный адрес с HTTPS: направьте поддомен (например `radar.anadept.tech`) на IP сервера, затем:
```bash
apt install -y caddy
```
```bash
printf 'radar.anadept.tech {\n  reverse_proxy 127.0.0.1:8000\n}\n' > /etc/caddy/Caddyfile && systemctl reload caddy
```
и впишите в `.env` `PUBLIC_URL=https://radar.anadept.tech`, затем `docker compose up -d`.

## Повседневные команды (из папки `/opt/lead-radar`)

| Что | Команда |
|---|---|
| Обновить до новой версии | `git pull && docker compose up -d --build` |
| Перезапустить | `docker compose restart` |
| Остановить всё | `docker compose stop` |
| Логи радара | `docker compose logs -f radar` |
| Проверка источников / вступление в чаты | сначала `docker compose stop radar`, потом `docker compose run --rm radar lead-radar check` (или `join`), потом `docker compose start radar` |
| Резервная копия базы | `docker compose exec db pg_dump -U radar radar > backup-$(date +%F).sql` |

Если `check` или `join` пишут «Аккаунт занят запущенным радаром» — остановите радар (`docker compose stop radar`),
выполните команду и запустите снова (`docker compose start radar`).

## Если что-то не так

| Что видно | Что сделать |
|---|---|
| `git clone`: Permission denied (publickey) | Ключ не добавлен в Deploy keys или добавлен в другой репозиторий (шаг 2). |
| `docker compose`: unknown command | `apt install -y docker-compose-v2`. |
| Бот молчит | Написали боту `/start`? Верный `NOTIFY_CHAT_ID`? Смотрите `docker compose logs radar`. |
| В логах `401` от OpenRouter | Неверный ключ или кончился баланс. |
| `login` не присылает код | Код приходит в приложение Telegram от «Telegram», а не по СМС. |
