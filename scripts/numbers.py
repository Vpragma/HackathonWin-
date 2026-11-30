"""Числа проекта одной командой: `py scripts/numbers.py` → `work/NUMBERS.md`. Сама работа — в `project_numbers.py`.

Имя файла совпадает со стандартным модулем `numbers`, а его зовёт `decimal`. Когда папка `scripts` стоит в путях первой
(так у каждого скрипта, запущенного из неё), Python нашёл бы вместо него этот файл. Поэтому при вызове под именем
`numbers` он отдаёт настоящий стандартный модуль; тест — `scripts/tests/test_numbers.py`.
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

if __name__ == "numbers":
    from importlib.machinery import PathFinder
    from importlib.util import module_from_spec

    _spec = PathFinder.find_spec("numbers", [p for p in sys.path if os.path.abspath(p or os.curdir) != HERE])
    if _spec is None or _spec.loader is None:
        raise ImportError("стандартный модуль numbers не найден")
    _module = module_from_spec(_spec)
    sys.modules["numbers"] = _module
    _spec.loader.exec_module(_module)

if __name__ == "__main__":
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    from project_numbers import main

    raise SystemExit(main())
