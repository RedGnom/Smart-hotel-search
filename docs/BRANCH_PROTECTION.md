# Защита основной ветки `main`

Защита ветки настраивается в GitHub один раз администратором репозитория:
**Settings → Branches → Add branch protection rule**.

## Параметры правила

| Параметр GitHub | Значение | Зачем |
|---|---|---|
| Branch name pattern | `main` | Правило действует на основную ветку |
| Require a pull request before merging | включено | Прямые push в `main` запрещены |
| Required approvals | `1` | Нужно код-ревью хотя бы одного участника |
| Dismiss stale pull request approvals when new commits are pushed | включено | После новых коммитов одобрение нужно получить заново |
| Require status checks to pass before merging | включено | Без зелёного CI merge невозможен |
| Status checks that are required | `Сборка и тесты` (workflow **CI**) | Проверка из `.github/workflows/ci.yml` |
| Require branches to be up to date before merging | включено | PR проверяется на актуальном `main` |
| Require conversation resolution before merging | включено | Все замечания ревью должны быть закрыты |
| Do not allow bypassing the above settings | включено (если доступно) | Правила действуют и для администраторов |
| Allow force pushes | выключено | История `main` не переписывается |
| Allow deletions | выключено | Ветку `main` нельзя удалить |

## Как проверить, что защита работает

1. Открыть PR, в котором CI красный.
2. Убедиться, что кнопка **Merge pull request** неактивна и GitHub показывает,
   что не выполнены обязательные проверки.
3. Исправить код, дождаться зелёного CI и одобрения ревьюера.
4. Убедиться, что после этого merge становится доступен.

## Примечание

Настройки branch protection хранятся на стороне GitHub и не являются файлом
репозитория. Этот документ фиксирует согласованные параметры, чтобы их можно
было воспроизвести при пересоздании репозитория.

## Вариант настройки через GitHub CLI

Если установлен `gh` и есть права администратора репозитория, правило можно
включить командой (имя проверки `Сборка и тесты` должно появиться в списке
после первого запуска workflow):

```bash
gh api --method PUT \
  -H "Accept: application/vnd.github+json" \
  /repos/RedGnom/Smart-hotel-search/branches/main/protection \
  --input - <<'JSON'
{
  "required_status_checks": {
    "strict": true,
    "contexts": ["Сборка и тесты"]
  },
  "enforce_admins": true,
  "required_pull_request_reviews": {
    "dismiss_stale_reviews": true,
    "required_approving_review_count": 1
  },
  "restrictions": null,
  "allow_force_pushes": false,
  "allow_deletions": false
}
JSON
```

Проверить текущие настройки:

```bash
gh api repos/RedGnom/Smart-hotel-search/branches/main/protection
```

