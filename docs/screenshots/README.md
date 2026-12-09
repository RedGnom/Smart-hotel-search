# Материалы для отчёта по ЛР № 6

В папке хранятся изображения и текстовые логи, использованные в отчёте
`Otchet_LR6_CI_CD.docx`.

| Файл | Что показывает |
|---|---|
| `ci_green.png` | Локальный прогон `pytest -v`: 13 passed, включая UT-11 и UT-05 |
| `ci_red.png` | Локальный прогон с намеренно сломанным UT-11: 1 failed, 12 passed |
| `pr_states.png` | Схема состояний pull request: красный CI блокирует merge, зелёный + одобрение разрешают |
| `ci_green.txt`, `ci_red.txt` | Полные текстовые логи соответствующих прогонов |
| `ci_build.txt` | Лог шага сборки `python -m compileall -q app tests` |

Изображения `ci_green.png` и `ci_red.png` получены из реальных локальных
прогонов тех же команд, которые выполняет workflow `.github/workflows/ci.yml`.
После публикации ветки в GitHub рядом с ними можно добавить скриншоты блока
Checks из pull request — порядок действий описан в `docs/GITHUB_DEMO.md`.
