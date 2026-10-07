"""Offline help and batch history for AGV Метки."""
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QTextBrowser, QTableWidget, QTableWidgetItem, QHeaderView)

from agv_core import VERSION
from app_state import batch_history


HELP = '''<h1>AGV Метки</h1>
<p>Подготовка меток для AGV: DXF для чертежа, STEP для CAD, 3MF и STL для печати.</p>
<h2>Первая партия</h2><ol>
<li>Во вкладке <b>Задание</b> откройте карту JTD/XML или работайте без карты.</li>
<li>Укажите количество. Программа выбирает свободные номера TAG, начиная с указанного номера.</li>
<li>Внесите номера, которые уже существуют, но отсутствуют на карте. Можно писать <b>519, 600–620</b>.</li>
<li>Выберите постоянную папку результатов. Для продолжения прежней работы укажите папку с файлом <b>AGV_DXF_registry.json</b>, а не подпапку одной партии.</li>
<li>Во вкладке <b>Метка</b> выберите двухслойную метку или ровную поверхность с заполнением, проверьте размеры.</li>
<li>Нажмите <b>Создать</b>. После завершения откройте результат.</li></ol>
<h2>Сброс параметров</h2>
<p>Во вкладке «Метка» нажмите <b>Вернуть параметры по умолчанию</b>: 87 × 87 мм, R6, база 0,9 мм, белый рисунок 0,3 мм, оси и подпись включены, рамка и заполнение выключены, рисунок вверх. Учёт TAG, карта, количество и размеры стола сохраняются.</p>
<h2>Размещение на столах</h2>
<p>Во вкладке <b>Принтер</b> включите <b>Сохранять сборки на столах</b>. Режим выключен по умолчанию. Укажите полезную ширину и глубину прямоугольной рабочей области, отступ от края и зазор между метками. Исходные 220 × 220 мм — пример, замените их размерами своего принтера. Общее количество меток задаётся во вкладке «Задание». Поле <b>Меток на plate</b> задаёт количество целых меток TAG на каждом столе. «Авто (максимум)» использует полную вместимость. Последний стол может быть неполным; число больше вместимости блокирует экспорт.</p>
<p>Программа раскладывает метки сеткой без изменения масштаба и разбивает партию на несколько столов. Кнопка <b>Показать размещение</b> показывает номера и положение меток на каждом столе. Отдельные метки сохраняются всегда; дополнительно появляются PLATE_0001, PLATE_0002 и т. д. в папках STEP, 3MF и STL. Координаты и состав столов записаны в manifest.json.</p>
<p>Импортируйте 3MF как одну сборку, сохраняя расположение. STL одного стола импортируйте вместе как части одного объекта. Не запускайте автоматическую расстановку, если хотите сохранить рассчитанные зазоры. Рабочая область должна учитывать недоступные зоны принтера; отступ и зазор задавайте с учётом планируемого brim/skirt.</p>
<h2>Печать рисунком вниз</h2>
<p>Переключатель <b>Рисунком к столу</b> работает независимо от сборок столов. Модель поворачивается на 180° вокруг X: белый рисунок и заполнение находятся на Z=0…0,3 мм, база — на Z=0,3…1,2 мм при стандартных толщинах. Это поворот всего изделия, а не перестановка слоёв. DXF и предпросмотр отдельной метки показывают исходную лицевую сторону.</p>
<h2>Номера и учёт</h2>
<p>«Нет на карте» — свободный номер внутри диапазона карты. «Новый» — номер вне этого диапазона. Программа заполняет пропуски <b>номеров</b>, а не места на карте. Карта никогда не изменяется.</p>
<p>Каждая папка результатов — отдельный учёт. Существующие файлы и реестр защищают от повторной выдачи. Настройки и последняя папка сохраняются между запусками и обновлениями. Черновик ручных номеров сохраняется локально; для общего учёта нажмите «Сохранить список» или выполните экспорт.</p>
<p>При обновлении с версий 1.x выберите прежнюю папку результатов. Переносить сами файлы не нужно. В меню «Файл» можно сохранить резервную копию реестра. Для переноса на другой ПК скопируйте всю папку результатов и выберите её в программе.</p>
<h2>Слои и печать</h2>
<p>По умолчанию: 87 × 87 мм, R6, чёрная база 0,9 мм + белый рисунок 0,3 мм = 1,2 мм. Надпись: TAG и восемь цифр. Каждая метка содержит 16 Data Matrix; это не обычный QR-код.</p>
<p>Заполнение пустот добавляет третью чёрную часть <b>BLACK_FILL</b> на высоте белого рисунка. Поверхность становится ровной, общая толщина не увеличивается. Сборка: база → белый паттерн → заполнение.</p>
<p>Предпочтительный формат для печати — 3MF. STL импортируйте вместе как части одного объекта, без изменения координат. Назначьте чёрный и белый материалы. Порядок печати и смену материалов задайте в слайсере. С заполнением нужна смена материалов внутри верхних слоёв. G-code программа не создаёт.</p>
<p>DXF остаётся плоским, с двумя или тремя слоями. STEP сохраняет объёмную сборку. Контуры дуг и букв аппроксимированы отрезками. В 3D вырезы расширены на 0,005 мм для корректной геометрии. Проверьте одну напечатанную метку датчиком AGV перед изготовлением партии.</p>
<h2>Если возникла ошибка</h2>
<p><b>Карта не найдена:</b> укажите её новое расположение либо явно выберите «Без карты».</p>
<p><b>Номеров недостаточно:</b> уменьшите количество или включите продолжение после максимума карты.</p>
<p><b>Нет доступа к папке:</b> выберите доступную папку в Документах или восстановите сетевое подключение. Не меняйте папку случайно: это отдельный учёт.</p>
<p><b>Экспорт занят:</b> дождитесь завершения другой копии программы. Отмена удаляет только незавершённую партию; ранее созданные файлы сохраняются.</p>
<p>Работа полностью локальная. Интернет, регистрация, Python и KOMPAS не требуются. История доступна по кнопке вверху окна. Удаление программы не удаляет папки результатов.</p>'''


def help_dialog(parent):
    dialog = QDialog(parent); dialog.setWindowTitle(f'Справка · AGV Метки {VERSION}')
    dialog.resize(760, 650)
    layout = QVBoxLayout(dialog)
    text = QTextBrowser(); text.setHtml(HELP); layout.addWidget(text)
    close = QPushButton('Закрыть'); close.clicked.connect(dialog.accept); layout.addWidget(close)
    return dialog


def history_dialog(parent, folder):
    rows = batch_history(folder)
    dialog = QDialog(parent); dialog.setWindowTitle('История партий'); dialog.resize(820, 490)
    layout = QVBoxLayout(dialog)
    label = QLabel(str(Path(folder))); label.setTextFormat(Qt.PlainText)
    label.setWordWrap(True); layout.addWidget(label)
    table = QTableWidget(len(rows), 4)
    table.setHorizontalHeaderLabels(['Дата', 'Меток', 'TAG', 'Файлы'])
    table.setSelectionBehavior(QTableWidget.SelectRows); table.setSelectionMode(QTableWidget.SingleSelection)
    table.setEditTriggers(QTableWidget.NoEditTriggers); table.verticalHeader().hide()
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
    table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
    for i, row in enumerate(rows):
        tags = row['tags']; summary = ', '.join(f'{n:08d}' for n in tags[:6])
        if len(tags)>6: summary += ' …'
        for j, value in enumerate([row['created_at'].replace('T',' ')[:19], str(len(tags)), summary,
                                    'Доступны' if row['exists'] else 'Папка перенесена']):
            table.setItem(i, j, QTableWidgetItem(value))
    layout.addWidget(table)
    if not rows: layout.addWidget(QLabel('В этой папке ещё нет зарегистрированных партий.'))
    actions = QHBoxLayout(); open_button = QPushButton('Открыть партию'); open_button.setEnabled(False)
    def update():
        i = table.currentRow(); open_button.setEnabled(0 <= i < len(rows) and rows[i]['exists'])
    def open_selected():
        i = table.currentRow()
        if 0 <= i < len(rows) and rows[i]['path'].is_dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(rows[i]['path'])))
    table.itemSelectionChanged.connect(update); table.cellDoubleClicked.connect(lambda *_: open_selected())
    open_button.clicked.connect(open_selected); actions.addWidget(open_button)
    close = QPushButton('Закрыть'); close.clicked.connect(dialog.accept); actions.addWidget(close)
    layout.addLayout(actions)
    if rows: table.selectRow(0)
    return dialog
