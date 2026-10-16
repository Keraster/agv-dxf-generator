"""Offline help and batch history for AGV Метки."""
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QTextBrowser, QTableWidget, QTableWidgetItem, QHeaderView, QLineEdit)

from agv_core import VERSION, issued_tags, release_issued_tags, UserError
from app_state import batch_history


HELP = '''<h1>AGV Метки</h1><h2>Башня и синхронизация Bambu Studio</h2><p>Пресет H2D Pro: X=42, Y=15, ширина 60 мм, глубина зоны 33 мм. Прямоугольная башня учитывает заданную ширину. Генератор проверяет отступ 15 мм, который Bambu Studio применяет при открытии проекта: X ≥ 40, X + ширина ≤ 310, Y ≥ 15, Y + глубина ≤ 305. Старый стандартный пресет башни обновляется автоматически, если нет ручной раскладки. Для своих настроек используйте проверку редактора или кнопку пресета. Старые 3MF нужно создать заново; автoрасстановка и другой принтер могут менять координаты. После изменения материалов проверьте фактический размер башни при нарезке.</p><h2>Только PLATE</h2><p>Во вкладке «Принтер» включите «Сохранять сборки на столах» и «Только сборки столов — без отдельных TAG». Выберите STEP, 3MF и/или STL. Отдельные TAG и DXF не создаются. Список номеров и состав столов сохраняются; все номера учитываются как выпущенные. Флажок запоминается, но не действует, когда сохранение сборок выключено.</p><h2>Перемещение башни очистки</h2><p>В редакторе кликните башню или выберите её в списке. Перетаскивайте мышью, используйте стрелки, X/Y, привязку к сетке, Ctrl+Z/Ctrl+Y. X/Y башни — координаты принтера. Положение общее для всех столов и сохраняется в 3MF после «Применить»; «Отмена» не меняет настройки. Конфликты с метками и выход за рабочую область блокируют применение. Во вкладке «Принтер» задаётся глубина зоны башни (40 мм по умолчанию); проверка учитывает кайму 3 мм и зазор. Точную глубину вычисляет слайсер — проверьте её после нарезки.</p><h2>H2D Pro: размещение и башня</h2><p>Вкладка «Принтер» → «Пресет H2D Pro: два сопла, 3×3». Рабочая область 300×320 мм начинается с X=25 мм. Спереди резервируется 50 мм под башню очистки, сетка сдвинута назад. Метки 87 мм: 3×3; крепления 100 мм: 2×2. Координаты редактора отсчитываются от рабочей области; при экспорте сборки добавляется смещение X. Башня задана в координатах принтера: X=42, Y=8 мм, ширина 45 мм. Положение можно изменить или отключить его запись. Глубину и окончательную форму башни вычисляет слайсер: проверьте её после нарезки. Открывайте 3MF как проект. Пресет не включает сохранение сборок автоматически и не меняет размеры метки или учёт TAG.</p><h2>Чистота печати 3MF</h2><p>Откройте новый 3MF как проект Bambu Studio для H2D Pro / 0,4 мм. Включён обход стенок (дополнительный путь до 50%), отключён пропуск ретракции внутри заполнения. Первый слой 20/30 мм/с; конструкция крепления сохранена. Для фактических чёрной и белой катушек выполните Flow Dynamics и Flow Rate. Профиль не устраняет загрязнение сопла или влажность пластика. Старые 3MF не обновляются; STEP и STL передают только геометрию.</p><h2>Толщина надписей и стрелок</h2><p>Вкладка «Метка»: штрих TAG и X/Y регулируется прибавкой или убавкой ширины в миллиметрах (0 — исходный шрифт). Для осей и стрелок задаётся полная ширина линии. Треугольники возле X и Y всегда закрашены. Изменения одинаково действуют в предпросмотре и файлах, не меняя высоту модели.</p><h2>Крепление к таре</h2><p>Включите «Для тары — с креплением». На вкладке геометрии задайте внутренний просвет и высоту распорок. Площадка 100 × 100 мм, её толщина редактируется (по умолчанию 10 мм); распорки толщиной 4 мм. Флажок «Без чёрной подложки под рисунком» оставляет чёрный и белый рисунок непосредственно на креплении. Чёрные коды, оси, X, Y и TAG сохраняются. QR всегда обращён к столу. Крепление MOUNT имеет отдельный материал: назначьте его в слайсере. При высоте распорок 50 мм и QR 1,2 мм общая высота — 61,2 мм.</p><p>Номера тары учитываются отдельно в подпапке «Метки_тары», без карты и обычных меток. Внесите занятые номера тары вручную; выпущенные номера запоминаются автоматически. Выберите нужные форматы DXF, STEP, 3MF, STL. DXF — плоская проекция; для объёмной модели используйте 3D-форматы.</p>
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
<p>Программа раскладывает метки сеткой без изменения масштаба и разбивает партию на несколько столов. Кнопка <b>Редактировать размещение</b> открывает редактор: перетаскивайте метки мышью или вводите X/Y левого нижнего угла в миллиметрах. «Применить» сохраняет позиции для STEP, 3MF и STL; «Отмена» оставляет прежнее размещение. Пересечения, недостаточные зазоры и выход за отступы блокируют применение. Можно вернуть автоматическое размещение всех столов. Ручные позиции сохраняются между запусками для текущей партии; изменение номеров, размеров метки, области стола или числа меток на plate сбрасывает их с уведомлением. Если флажок «Только сборки столов — без отдельных TAG» выключен, отдельные метки сохраняются вместе со сборками. При включении создаются только PLATE_0001, PLATE_0002 и т. д. в папках STEP, 3MF и STL. Координаты и состав столов записаны в manifest.json.</p>
<p>Выделение группы: Ctrl + клик; Ctrl+A на столе выделяет все метки. Перетаскивание и ввод X/Y перемещают всю выделенную группу. Стрелки на столе сдвигают на 1 мм, Shift — на 10 мм, Alt — на 0,1 мм. Ctrl+Z отменяет действие, Ctrl+Y или Ctrl+Shift+Z повторяет; история хранит до 100 действий в открытом редакторе, включая автоматическую раскладку. Для выравнивания выберите края, центры, центр стола или равные интервалы (от трёх меток). Несколько меток выравниваются по границам группы, одна — по рабочей области стола. Привязку при перетаскивании можно включить и настроить её шаг. Пересечения после выравнивания нужно устранить перед применением.</p>
<p>Импортируйте 3MF как одну сборку, сохраняя расположение. STL одного стола импортируйте вместе как части одного объекта. Не запускайте автоматическую расстановку, если хотите сохранить рассчитанные зазоры. Рабочая область должна учитывать недоступные зоны принтера; отступ и зазор задавайте с учётом планируемого brim/skirt.</p>
<h2>Печать рисунком вниз</h2>
<p>Переключатель <b>Рисунком к столу</b> работает независимо от сборок столов. Модель поворачивается на 180° вокруг X: белый рисунок и заполнение находятся на Z=0…0,3 мм, база — на Z=0,3…1,2 мм при стандартных толщинах. Это поворот всего изделия, а не перестановка слоёв. DXF и предпросмотр отдельной метки показывают исходную лицевую сторону.</p>
<h2>Номера и учёт</h2>
<p>«Нет на карте» — свободный номер внутри диапазона карты. «Новый» — номер вне этого диапазона. Программа заполняет пропуски <b>номеров</b>, а не места на карте. Карта никогда не изменяется.</p>
<p>Каждая папка результатов — отдельный учёт. Существующие файлы и реестр защищают от повторной выдачи. Настройки и последняя папка сохраняются между запусками и обновлениями. Черновик ручных номеров сохраняется локально; для общего учёта нажмите «Сохранить список» или выполните экспорт.</p>
<p>При обновлении с версий 1.x выберите прежнюю папку результатов. Переносить сами файлы не нужно. В меню «Файл» можно сохранить резервную копию реестра. Для переноса на другой ПК скопируйте всю папку результатов и выберите её в программе.</p>
<h2>Брак и повторная печать</h2>
<p>В разделе «Новые номера» кнопка «Созданные метки: удалить / повторить» открывает список созданных TAG текущей папки. Выберите один или несколько номеров (Ctrl/Shift), затем «Удалить из учёта» для снятия бракованных меток с учёта. Старые файлы и история партий сохраняются; карта и ручные исключения по-прежнему учитываются. «Повторить выбранные» подготавливает выбранные номера к новой печати. Для любых номеров включите «Указать TAG / повторная печать» и введите TAG или диапазоны, например 519, 600–605. В этом режиме занятость в учёте и карте не проверяется; создаётся новая папка партии без перезаписи предыдущей. Каждый TAG из списка печатается один раз, до 5000 разных номеров за партию. После экспорта номера снова учитываются как созданные. Текст списка сохраняется между запусками, но режим повторов при новом запуске выключен.</p>
<h2>Слои и печать</h2>
<p>По умолчанию: 87 × 87 мм, R6, чёрная база 0,9 мм + белый рисунок 0,3 мм = 1,2 мм. Надпись: TAG и восемь цифр. Каждая метка содержит 16 Data Matrix; это не обычный QR-код.</p>
<p>Заполнение пустот объединяется с чёрной подложкой BLACK_BASE в одно тело. Белый рисунок WHITE_PATTERN остаётся отдельной частью. Поверхность становится ровной, общая толщина не увеличивается. Отдельного BLACK_FILL нет.</p>
<p>Предпочтительный формат для печати — 3MF. Открывайте как проект: H2D Pro, сопло 0,4 мм, Arachne: первый слой 0,1 мм, рисунок до 0,2 мм, крепление до 0,28 мм, стол Textured PEI, Generic PLA. Рисунок заполнен на 100%, MOUNT — на 15% с тремя периметрами. Выберите фактические катушки и проверьте место башни очистки на плотных столах. Параметры пластика можно менять. Результат проверяется пробной печатью. STL импортируйте вместе как части одного объекта, без изменения координат. Назначьте чёрный и белый материалы. Порядок печати и смену материалов задайте в слайсере. С заполнением нужна смена материалов внутри верхних слоёв. G-code программа не создаёт.</p>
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


class IssuedTagsDialog(QDialog):
    def __init__(self,parent,folder):
        super().__init__(parent)
        self.folder=folder; self.reprint_tags=[]
        self.setWindowTitle('Созданные метки — учёт и повторная печать'); self.resize(680,580)
        ui=QVBoxLayout(self)
        description=QLabel('Выберите метки с Ctrl/Shift. Удаление снимает их с учёта созданных в выбранной папке. Файлы и история сохраняются. Номера на карте и в ручном списке остаются занятыми; для них используйте повторную печать.')
        description.setWordWrap(True); ui.addWidget(description)
        self.search=QLineEdit(); self.search.setPlaceholderText('Поиск по номеру TAG'); ui.addWidget(self.search)
        self.table=QTableWidget(0,1); self.table.setHorizontalHeaderLabels(['Созданный TAG'])
        self.table.setSelectionBehavior(QTableWidget.SelectRows); self.table.setSelectionMode(QTableWidget.ExtendedSelection)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers); self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        ui.addWidget(self.table)
        self.status=QLabel(); self.status.setWordWrap(True); ui.addWidget(self.status)
        row=QHBoxLayout(); ui.addLayout(row)
        self.remove_button=QPushButton('Удалить из учёта'); row.addWidget(self.remove_button)
        self.repeat_button=QPushButton('Повторить выбранные'); row.addWidget(self.repeat_button)
        close=QPushButton('Закрыть'); row.addWidget(close); close.clicked.connect(self.accept)
        self.remove_button.clicked.connect(self.remove_selected); self.repeat_button.clicked.connect(self.repeat_selected)
        self.search.textChanged.connect(self.filter_rows); self.table.itemSelectionChanged.connect(self.update_buttons)
        for button in (close,self.remove_button,self.repeat_button): button.setAutoDefault(False)
        self.reload()

    def reload(self):
        self.tags=sorted(issued_tags(self.folder,include_manual=False))
        self.table.setRowCount(len(self.tags))
        for row,tag in enumerate(self.tags): self.table.setItem(row,0,QTableWidgetItem(f'{tag:08d}'))
        self.table.clearSelection(); self.filter_rows()
        self.status.setText(f'В учёте созданных: {len(self.tags)}.')

    def filter_rows(self):
        query=self.search.text().strip().lower().replace('tag','').strip()
        self.table.clearSelection()
        for row,tag in enumerate(self.tags): self.table.setRowHidden(row,query not in f'{tag:08d}')
        self.update_buttons()

    def selected_tags(self):
        return [self.tags[index.row()] for index in self.table.selectionModel().selectedRows() if index.row()<len(self.tags) and not self.table.isRowHidden(index.row())]

    def update_buttons(self):
        count=len(self.selected_tags())
        self.remove_button.setEnabled(count>0); self.repeat_button.setEnabled(0<count<=5000)

    def remove_selected(self):
        try:
            removed=release_issued_tags(self.folder,self.selected_tags())
            self.reload(); self.status.setText(f'Снято с учёта: {len(removed)}. Файлы и история сохранены.')
        except (UserError,OSError) as exc:
            self.status.setText(str(exc))

    def repeat_selected(self):
        self.reprint_tags=self.selected_tags()
        if self.reprint_tags: self.accept()
