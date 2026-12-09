# Как воспроизвести демонстрацию CI в GitHub

Инструкция для финальной проверки лабораторной работы: как получить реальные
скриншоты зелёного и красного прогонов в pull request.

## 1. Подготовка

Убедитесь, что локальный `.env` не попадёт в Git:

```bash
git status --ignored
git check-ignore .env
```

В выводе `git status` файла `.env` быть не должно. Если репозиторий ещё не
инициализирован, выполните `git init` и добавьте remote:

```bash
git remote add origin https://github.com/RedGnom/Smart-hotel-search.git
```

## 2. Ветка и первый PR (зелёный прогон)

```bash
git switch -c feature/lab6-ci-cd
git add .
git status --short
git commit -m "ci: add GitHub Actions pipeline and lab 5 ranking test"
git push -u origin feature/lab6-ci-cd
```

Откройте pull request в `main`. GitHub автоматически запустит workflow
**CI → Сборка и тесты**. Дождитесь зелёного статуса и сделайте скриншот:

- список шагов workflow;
- блок Checks в PR со статусом «Все проверки пройдены»;
- доступную кнопку **Merge pull request**.

Сохраните скриншоты в `docs/screenshots/` (например, `pr_green.png`).

## 3. Намеренная поломка (красный прогон)

В ветке `feature/lab6-ci-cd` откройте `tests/test_lab5_specs.py` и замените
ожидаемый порядок в UT-11:

```python
assert [card.match_score for card in ranked] == [72, 94, 85]  # намеренная поломка
```

Закоммитьте и отправьте изменение:

```bash
git add tests/test_lab5_specs.py
git commit -m "test: intentionally break UT-11 to demo red pipeline"
git push
```

Workflow запустится повторно и станет красным. Сделайте скриншоты:

- упавший шаг **Прогнать тесты** и `AssertionError`;
- блок Checks в PR с красным статусом;
- заблокированная кнопка **Merge pull request** и сообщение о непройденной
  обязательной проверке.

Сохраните скриншоты как `pr_red.png`.

## 4. Исправление (снова зелёный)

Верните правильное ожидание:

```python
assert [card.match_score for card in ranked] == [94, 85, 72]
```

Закоммитьте, отправьте и дождитесь зелёного workflow. Сделайте скриншот
`pr_green_after_fix.png`: CI зелёный, кнопка merge доступна после одобрения
ревьюера.

## 5. Защита ветки main

В GitHub откройте **Settings → Branches → Add branch protection rule** и
настройте параметры из `docs/BRANCH_PROTECTION.md`. Сделайте скриншот страницы
настроек и добавьте его в отчёт.

## 6. Куда вставить скриншоты в отчёте

В отчёте `Otchet_LR6_CI_CD.docx` раздел 6 содержит рисунки 1–3. Реальные
скриншоты GitHub можно добавить рядом с ними или заменить схему на рисунке 3:

- зелёный прогон — после рисунка 1;
- красный прогон и заблокированный merge — после рисунка 2;
- настройки branch protection — в разделе 7.
