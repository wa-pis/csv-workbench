# csv-preview Specification

## Purpose
Открывать локальные CSV и просматривать их с подгрузкой при прокрутке без изменения исходных файлов.

## Requirements

### Requirement: Открытие локального CSV
Приложение SHALL открывать выбранный пользователем локальный CSV с автоматически определяемой кодировкой, с разделителем и режимом заголовка, выбранными при открытии, без записи в исходный файл.

#### Scenario: Открытие корректного файла
- **WHEN** пользователь выбирает CSV с заголовками, экранированной запятой внутри поля и значением `00123`
- **THEN** приложение показывает заголовки и первую порцию, сохраняя запятую внутри поля и начальные нули

#### Scenario: CSV только с заголовком
- **WHEN** файл содержит строку заголовка без записей
- **THEN** таблица показывает столбцы без строк и дополнительные строки не подгружаются

#### Scenario: CSV в другой кодировке
- **WHEN** пользователь открывает CSV в UTF-16 с BOM или в распознаваемой однобайтовой кодировке
- **THEN** просмотр, сортировка, частоты и экспорт используют декодированный текст, а исходник остаётся неизменным

#### Scenario: Настройка формата
- **WHEN** пользователь выбирает файл с запятыми, точкой с запятой или табуляцией
- **THEN** приложение предлагает разделитель по образцу и показывает предпросмотр
- **AND** пользователь может изменить разделитель и отключить заголовок перед открытием

#### Scenario: Файл без заголовка
- **WHEN** пользователь отключает заголовок
- **THEN** первая запись остаётся данными, а столбцы получают стабильные имена
- **AND** Save сохраняет разделитель и отсутствие заголовка, а сессия запоминает настройки

#### Scenario: Свой разделитель
- **WHEN** пользователь вводит один печатный ASCII-символ, отличный от двойной кавычки, в режиме Custom
- **THEN** предпросмотр и операции над файлом используют этот разделитель
- **AND** Save и Save As сохраняют разделитель, а сессия запоминает его

#### Scenario: Недопустимый разделитель
- **WHEN** свой разделитель пустой или не поддерживается
- **THEN** диалог показывает ошибку и блокирует открытие до исправления

#### Scenario: Ручная кодировка и кавычки
- **WHEN** пользователь выбирает кодировку или меняет символ кавычек
- **THEN** приложение сразу обновляет предпросмотр и применяет настройки при чтении всего файла
- **AND** в случае ошибки декодирования или недопустимой кавычки диалог показывает ошибку и позволяет изменить настройки

#### Scenario: Сохранение ручного формата
- **WHEN** пользователь сохраняет CSV через Save или Save As
- **THEN** приложение записывает файл с выбранной кавычкой и ручной кодировкой, а при автоматической кодировке пишет UTF-8
- **AND** если правку нельзя закодировать, исходный файл и существующий файл назначения остаются неизменными

#### Scenario: Повторное открытие сессии
- **WHEN** пользователь открывает сохранённую сессию с ручным форматом
- **THEN** приложение восстанавливает кодировку и символ кавычек, а у старых сессий без этих настроек использует Auto и двойную кавычку

#### Scenario: Открытие перетаскиванием
- **WHEN** пользователь перетаскивает один локальный файл CSV или TSV в окно приложения
- **THEN** приложение показывает тот же диалог формата с предпросмотром, что и при выборе файла через Open CSV
- **AND** отмена диалога оставляет текущую таблицу без изменений

#### Scenario: Неподдерживаемое перетаскивание
- **WHEN** пользователь перетаскивает несколько файлов, каталог, удалённый URL или файл другого типа
- **THEN** приложение игнорирует сброс

### Requirement: Видимые ошибки чтения
Приложение SHALL сообщать об ошибке открытия или догрузки строк и сохранять последнюю успешно показанную таблицу и позицию.

#### Scenario: Неудачная замена открытого файла
- **WHEN** пользователь выбирает недоступный файл при уже открытой таблице
- **THEN** приложение показывает ошибку, а текущая таблица и позиция прокрутки остаются на месте

### Requirement: Выборка по всему CSV
Приложение SHALL применять несколько текстовых условий по выбранным столбцам, текстовую сортировку по одному столбцу и выбор видимых столбцов до разбиения результата на страницы. Фильтр по подстроке не учитывает регистр; настройки фильтра и сортировки можно сбросить.

#### Scenario: Строки за пределами первой страницы
- **WHEN** пользователь применяет фильтр и сортировку, а совпадения находятся в том числе после исходной строки 200
- **THEN** результат начинается с первой страницы отфильтрованных и отсортированных строк, включая совпадения за пределами исходной страницы

#### Scenario: Видимые столбцы
- **WHEN** пользователь оставляет хотя бы один столбец и скрывает остальные
- **THEN** таблица отображает только выбранные столбцы в исходном порядке; фильтр и сортировка продолжают работать по столбцам источника

#### Scenario: Фильтр без совпадений
- **WHEN** фильтр не находит ни одной строки
- **THEN** таблица показывает выбранные заголовки без строк; дополнительные строки не подгружаются

#### Scenario: Несколько условий
- **WHEN** пользователь задаёт несколько буквальных подстрок и выбирает AND или OR
- **THEN** строка включается при совпадении всех или хотя бы одного условия соответственно; одинаковая выборка используется для просмотра, сортировки, unique и экспорта независимо от загруженных строк

#### Scenario: Условия удалены
- **WHEN** пользователь удаляет все условия или оставляет подстроки пустыми
- **THEN** фильтрация не исключает строки

### Requirement: Подгрузка при прокрутке
Приложение SHALL показывать первую порцию строк и добавлять последующие порции в конец таблицы при прокрутке к нижней границе без замены уже загруженных строк.

#### Scenario: Последняя запись
- **WHEN** пользователь прокручивает таблицу с 201 записью к концу первых 200 строк
- **THEN** строка 201 добавляется в конец, а строки 1–200 остаются доступны прокруткой

### Requirement: Статистика файла
Приложение SHALL показывать размер исходного файла, число исходных записей и число строк, уже загруженных в текущую таблицу.

#### Scenario: Подсчёт и догрузка
- **WHEN** открыт CSV из 201 записи и подгружена последняя строка
- **THEN** после завершения подсчёта статистика показывает 201 исходную и 201 загруженную строку

### Requirement: Экспорт текущей выборки в CSV
Приложение SHALL экспортировать все строки текущей выборки с учётом фильтра, сортировки и видимых столбцов в отдельный CSV или TSV. До выбора пути приложение SHALL позволять указать разделитель, кодировку, символ кавычек и наличие заголовка независимо от формата открытого файла. По умолчанию используются UTF-8 без BOM, запятая, двойные кавычки и заголовок.

#### Scenario: Часть строк ещё не подгружена
- **WHEN** пользователь экспортирует выборку, содержащую больше строк, чем загружено в таблицу
- **THEN** CSV содержит все совпадения в порядке выборки и только видимые столбцы

#### Scenario: Нет совпадений
- **WHEN** выборка пуста
- **THEN** CSV содержит только заголовки видимых столбцов, если они включены, иначе файл пуст

#### Scenario: Защита исходника и назначения
- **WHEN** выбран исходный файл или его псевдоним либо запись завершается ошибкой
- **THEN** приложение сообщает об ошибке, не меняя исходник и существующее назначение

#### Scenario: Свой формат экспорта
- **WHEN** пользователь выбирает табуляцию или свой разделитель, кодировку и кавычки, а также отключает заголовок
- **THEN** экспорт использует эти настройки для всех записей текущей выборки, включая несохранённые правки
- **AND** при табуляции приложение предлагает имя файла с расширением .tsv

#### Scenario: Символ недоступен в кодировке
- **WHEN** выбранная кодировка не может представить выгружаемый текст
- **THEN** приложение сообщает об ошибке и оставляет прежний файл назначения без изменений

### Requirement: Фоновые операции и отмена
Приложение SHALL выполнять открытие CSV, смену выборки, догрузку, подсчёт и экспорт вне потока интерфейса и предоставлять отмену активных операций.

#### Scenario: Отмена смены выборки
- **WHEN** пользователь отменяет выполняющуюся выборку
- **THEN** предыдущая таблица и её настройки остаются доступны, а отменённый результат не применяется

#### Scenario: Отмена экспорта
- **WHEN** пользователь отменяет экспорт до атомарной публикации результата
- **THEN** исходник и существующее назначение остаются неизменными

#### Scenario: Тяжёлые операции в нескольких вкладках
- **WHEN** вкладки запрашивают одновременно операции над исходными файлами
- **THEN** окно выполняет не более одной тяжёлой операции одновременно и показывает ожидающие задачи
- **AND** вкладки остаются доступны для переключения и чтения страниц готовых результатов

#### Scenario: Отмена активной или ожидающей операции
- **WHEN** пользователь нажимает Cancel в выбранной вкладке
- **THEN** её ожидающие операции отменяются, а выполняющиеся получают сигнал отмены и освобождают созданные ими временные файлы
- **AND** операции и результаты других вкладок не отменяются

### Requirement: Ограниченная память просмотра
Таблица SHALL хранить ограниченное число строк в памяти независимо от глубины прокрутки и позволять вернуться к ранее просмотренным строкам.

#### Scenario: Длительная прокрутка
- **WHEN** пользователь прокручивает дальше размера буфера и возвращается назад
- **THEN** приложение снова показывает соответствующие строки, а размер буфера остаётся ограниченным

### Requirement: Уникальные значения столбца
Приложение SHALL показывать различные значения выбранного столбца и их частоту по всей текущей выборке. Пользователь может оставить только значения с частотой один.

#### Scenario: Повторы за пределами видимой таблицы
- **WHEN** одно значение встречается как в загруженных, так и в ещё не загруженных строках выборки
- **THEN** список показывает значение один раз с полной частотой, а режим одиночных значений его исключает

### Requirement: Предпросмотр SQL выборки
Приложение SHALL показывать доступный для копирования SQL текущей визуальной выборки и порядок его параметров без выполнения запроса или повторного чтения файла.

#### Scenario: Активные фильтры, сортировка и видимые столбцы
- **WHEN** пользователь открывает предпросмотр SQL для текущей выборки
- **THEN** SQL описывает выбранные столбцы, условия AND/OR и сортировку по всему CSV без ограничений буфера
- **AND** параметры показаны отдельно от текста SQL, включая обозначение входного CSV в UTF-8

### Requirement: Редактор SQL для открытого CSV
Приложение SHALL выполнять один запрос SELECT к таблице csv_data со всеми строками открытого CSV в фоновом режиме с возможностью отмены. Пользовательский запрос не должен получать доступ к внешним файлам.

#### Scenario: Фоновая агрегация
- **WHEN** пользователь запускает запрос с группировкой
- **THEN** приложение показывает первые 200 строк результата и отмечает наличие дополнительных строк
- **AND** текущая визуальная выборка остаётся неизменной

#### Scenario: Доступ за пределами открытого CSV
- **WHEN** запрос пытается прочитать другой файл или содержит несколько инструкций
- **THEN** приложение сообщает об ошибке и не выполняет запрещённое действие

### Requirement: Сохранение визуальной сессии
Приложение SHALL сохранять ссылку на исходный CSV и настройки визуальной выборки в отдельном файле и восстанавливать выборку при его открытии.

#### Scenario: Восстановление выборки
- **WHEN** пользователь открывает сохранённую сессию
- **THEN** CSV открывается с сохранёнными фильтрами AND/OR, сортировкой и видимыми столбцами

#### Scenario: Ошибка открытия
- **WHEN** файл сессии повреждён или исходный CSV недоступен
- **THEN** приложение сообщает об ошибке и сохраняет текущее представление

### Requirement: Повторно используемые цепочки преобразований
Редактор SHALL сохранять и открывать UTF-8 файлы SQL с цепочкой преобразований для таблицы csv_data.

#### Scenario: Повторное применение
- **WHEN** пользователь открывает сохранённую цепочку с несколькими этапами WITH
- **THEN** текст загружается без выполнения
- **AND** при нажатии Run этапы применяются к текущему CSV

### Requirement: Компактное представление таблицы
Приложение SHALL размещать команды в компактной верхней панели, таблицу в свободной области окна и статистику файла внизу.

#### Scenario: Действия со столбцом
- **WHEN** пользователь нажимает кнопку сортировки или фильтра в заголовке столбца CSV
- **THEN** соответствующее действие применяется ко всему файлу
- **AND** заголовки показывают активный фильтр и направление сортировки

### Requirement: Редактирование ячеек исходного CSV
Приложение SHALL позволять редактировать значения в исходном представлении и экспортировать исправленную копию без изменения оригинала.

#### Scenario: Экспорт после прокрутки
- **WHEN** пользователь редактирует ячейку, прокручивает таблицу и экспортирует CSV
- **THEN** копия включает изменённое значение и все строки, включая ещё не загруженные в таблицу

### Requirement: Редактирование текущей выборки CSV
Приложение SHALL позволять редактировать ячейки отфильтрованной и отсортированной таблицы и применять правки до фильтрации, сортировки и экспорта, сохраняя привязку к исходной записи.

#### Scenario: Изменение ключа сортировки или фильтра
- **WHEN** пользователь меняет значение в текущей выборке
- **THEN** строка занимает новое место либо исчезает согласно текущим условиям
- **AND** при изменении условий предыдущие правки остаются доступны без повторного открытия файла

### Requirement: Сохранение всего CSV и история правок
Приложение SHALL сохранять все строки и столбцы в исходном порядке через Save и Save As, независимо от активной выборки. Экспорт SHALL использовать текущую выборку и оставаться отдельной операцией.

#### Scenario: Сохранение при активном фильтре
- **WHEN** пользователь сохраняет исправленный CSV при активном фильтре и сортировке
- **THEN** файл содержит все строки и столбцы с правками в исходном порядке

#### Scenario: Отмена и повтор
- **WHEN** пользователь отменяет или повторяет правку ячейки
- **THEN** значение соответствующей исходной записи и текущая выборка обновляются
- **AND** история доступна после сохранения

### Requirement: Операции с диапазонами и строками
Таблица SHALL поддерживать копирование и вставку диапазонов, очистку выделенных ячеек, добавление, дублирование и удаление строк.

#### Scenario: Пакетная правка
- **WHEN** пользователь вставляет блок либо меняет выделенные ячейки или строки
- **THEN** текущая выборка пересчитывается и вся операция отменяется или повторяется одним шагом
- **AND** Save сохраняет весь изменённый CSV, а экспорт ограничен выборкой

### Requirement: Отдельные действия сортировки и фильтра в заголовке
Приложение SHALL показывать отдельные элементы сортировки и фильтра для каждого столбца CSV.

#### Scenario: Цикл сортировки
- **WHEN** пользователь нажимает стрелку сортировки
- **THEN** состояние циклически меняется от возрастания к убыванию и отсутствию сортировки
- **AND** обычный клик убирает остальные ключи, а Alt сохраняет их и добавляет или обновляет ключ нажатого столбца

#### Scenario: Кнопка фильтра
- **WHEN** пользователь нажимает кнопку фильтра
- **THEN** открываются условия столбца без изменения ключей сортировки

### Requirement: Пресеты формата CSV и TSV
Приложение SHALL сохранять именованные наборы из разделителя, кодировки, символа кавычек и наличия заголовка. Списки открытия и экспорта SHALL храниться отдельно и быть доступны после перезапуска.

#### Scenario: Повторное открытие с пресетом
- **WHEN** пользователь выбирает сохранённый пресет в диалоге открытия
- **THEN** приложение восстанавливает все четыре поля и сразу обновляет предпросмотр с выбранным форматом

#### Scenario: Повторный экспорт с пресетом
- **WHEN** пользователь выбирает сохранённый пресет в диалоге экспорта
- **THEN** приложение восстанавливает все четыре поля и использует их при экспорте текущей выборки

#### Scenario: Повторное имя
- **WHEN** пользователь сохраняет пресет под именем, которое уже есть в текущем списке
- **THEN** приложение заменяет пресет только после подтверждения

#### Scenario: Переименование
- **WHEN** пользователь задаёт новое свободное имя для пресета
- **THEN** приложение сохраняет его формат под новым именем, сохраняя назначение по умолчанию, если оно было
- **AND** имя другого пресета не перезаписывается

#### Scenario: Удаление
- **WHEN** пользователь подтверждает удаление пресета
- **THEN** приложение удаляет пресет и сбрасывает назначение по умолчанию, если оно указывало на этот пресет

#### Scenario: Отдельные значения по умолчанию
- **WHEN** пользователь назначает пресет по умолчанию для открытия или экспорта
- **THEN** при следующем показе соответствующего диалога он применяется автоматически, при открытии обновляя предпросмотр
- **AND** назначение другого диалога не изменяется

#### Scenario: Сброс назначения
- **WHEN** пользователь очищает назначение по умолчанию
- **THEN** при следующем показе диалог использует обычный стартовый формат, а пресет остаётся в списке

#### Scenario: Перенос между компьютерами
- **WHEN** пользователь экспортирует пресеты и импортирует файл на другом компьютере
- **THEN** JSON переносит оба списка и оба назначения по умолчанию, включая отсутствие назначения
- **AND** локальные пресеты без совпадений остаются в списках

#### Scenario: Совпадение при импорте
- **WHEN** в JSON и локальных настройках есть одноимённый пресет в одном списке
- **THEN** приложение показывает конфликты и заменяет записи только после подтверждения
- **AND** отказ оставляет оба списка и назначения без изменений

#### Scenario: Ошибка в JSON
- **WHEN** JSON не читается, содержит неподдерживаемую версию, некорректный пресет или назначение на отсутствующий пресет
- **THEN** приложение сообщает об ошибке и не изменяет ни один список

### Requirement: Недавние файлы CSV и TSV
Приложение SHALL хранить до десяти незакреплённых недавних CSV/TSV, все закреплённые записи и форматы их открытия локально между запусками.

#### Scenario: Повторное открытие
- **WHEN** пользователь выбирает файл из File → Open Recent
- **THEN** файл открывается с последним разделителем, кодировкой, символом кавычек и настройкой заголовка
- **AND** успешное открытие перемещает незакреплённую запись в начало обычной истории без дублирования, а у закреплённой сохраняет позицию

#### Scenario: Сохранение под новым именем
- **WHEN** Save As успешно сохраняет документ по новому пути
- **THEN** новый путь появляется в обычной истории с форматом сохранённого файла или обновляет уже существующую запись

#### Scenario: Ошибка повторного открытия
- **WHEN** недавний файл удалён, перемещён или не читается
- **THEN** приложение сообщает об ошибке, сохраняет текущую таблицу и не обновляет порядок истории

#### Scenario: Закрепление и открепление
- **WHEN** пользователь закрепляет недавний файл
- **THEN** запись появляется над обычной историей, сохраняется между запусками и не вытесняется новыми файлами
- **AND** открепление возвращает запись в начало обычной истории

#### Scenario: Удаление отдельной записи
- **WHEN** пользователь удаляет закреплённую или обычную запись
- **THEN** запись исчезает из истории, а исходный файл остаётся на диске

#### Scenario: Очистка истории
- **WHEN** пользователь очищает незакреплённую историю
- **THEN** приложение удаляет только незакреплённые записи и сохраняет закреплённые вместе с их форматом

### Requirement: Вкладки CSV и TSV
Приложение SHALL поддерживать несколько CSV/TSV в одном окне с независимыми настройками формата, выборкой и несохранёнными правками.

#### Scenario: Открытие и переключение
- **WHEN** пользователь открывает ещё один файл через диалог, историю, сессию или перетаскивание и возвращается на прежнюю вкладку
- **THEN** обе таблицы остаются открытыми, а фильтры, сортировка, несохранённые правки и история отмены сохраняются отдельно

#### Scenario: Повторное открытие
- **WHEN** пользователь открывает уже открытый документ
- **THEN** приложение выбирает его вкладку и сохраняет её состояние

#### Scenario: Закрытие с правками
- **WHEN** пользователь закрывает изменённую вкладку или окно с изменёнными документами
- **THEN** приложение требует подтверждения перед отбрасыванием правок
- **AND** отказ сохраняет вкладки и их правки

#### Scenario: Путь назначения открыт
- **WHEN** пользователь пытается сохранить или экспортировать данные в файл, открытый или записываемый в другой вкладке
- **THEN** приложение сообщает об этом и оставляет файл без изменений

### Requirement: Сессия вкладок окна
Приложение SHALL сохранять в одном файле сессии порядок открытых вкладок, активную вкладку, путь, формат, фильтры, сортировку и видимые столбцы каждого файла. Сессия SHALL ссылаться на исходные файлы и не записывать несохранённые правки ячеек.

#### Scenario: Восстановление окна
- **WHEN** пользователь восстанавливает сохранённую сессию
- **THEN** файлы открываются в сохранённом порядке, с их форматами и выборками
- **AND** приложение выбирает сохранённую активную вкладку

#### Scenario: Защита старого окна
- **WHEN** восстановление отменено, любой файл сессии не открывается или пользователь отказывается отбросить несохранённые правки
- **THEN** текущие вкладки и их правки остаются на месте

#### Scenario: Одиночная сессия
- **WHEN** пользователь восстанавливает одиночную сессию предыдущего формата
- **THEN** приложение восстанавливает её как окно с одной вкладкой

### Requirement: Навигация по CSV и вкладкам с клавиатуры
Приложение SHALL поддерживать стандартные сочетания открытия файла, управления вкладками и перехода к краям текущей выборки.

#### Scenario: Постраничная прокрутка с подгрузкой
- **WHEN** пользователь нажимает Page Down и таблица подгружает строки или удаляет строки из начала буфера
- **THEN** видимая позиция и текущая ячейка сохраняются, пока соответствующая строка остаётся в буфере
- **AND** следующее нажатие продолжает прокрутку вниз

#### Scenario: Переход к краям выборки
- **WHEN** в таблице нажимают Home или End либо платформенное сочетание перехода к началу или концу
- **THEN** приложение переходит к первой или последней строке всей текущей выборки, при необходимости подгружая её в фоне
- **AND** число строк в буфере остаётся ограниченным

#### Scenario: Управление вкладками
- **WHEN** пользователь вызывает стандартную команду открытия, создания, закрытия или переключения вкладки
- **THEN** открывается диалог выбора CSV/TSV либо выполняется соответствующее действие с вкладкой
- **AND** закрытие учитывает несохранённые правки и оставляет фокус в текущей вкладке

### Requirement: Выравнивание вкладок CSV и TSV
Приложение SHALL располагать вкладки CSV и TSV у левого края окна.

#### Scenario: Открытие второй вкладки
- **WHEN** пользователь открывает второй файл CSV или TSV в том же окне
- **THEN** вторая вкладка появляется справа от первой
- **AND** левая граница первой вкладки остаётся на месте

### Requirement: Переход к строке CSV по номеру
Приложение SHALL позволять перейти к строке по номеру начиная с 1 в текущей выборке активной вкладки.

#### Scenario: Строка вне буфера
- **WHEN** пользователь вводит существующий номер строки, которая ещё не подгружена
- **THEN** приложение подгружает нужную страницу отменяемой фоновой операцией и выделяет строку
- **AND** нумерация учитывает порядок фильтрации и сортировки, а буфер остаётся ограниченным

#### Scenario: Неверный номер
- **WHEN** пользователь вводит неверный номер или номер за пределами выборки
- **THEN** приложение сообщает об ошибке и сохраняет текущую таблицу и выделение

### Requirement: Поиск по текущей выборке CSV
Приложение SHALL открывать панель Find по платформенному сочетанию Ctrl/⌘+F, искать текст без учёта регистра в видимых столбцах и подсвечивать совпадающие ячейки.

#### Scenario: Совпадение вне буфера
- **WHEN** пользователь ищет следующее или предыдущее совпадение
- **THEN** приложение находит ячейку во всей текущей выборке с учётом фильтров, сортировки и несохранённых правок
- **AND** при необходимости подгружает строку и выделяет ячейку, сохраняя ограниченный буфер

#### Scenario: Отмена и смена данных
- **WHEN** пользователь отменяет поиск, меняет текст, правит данные или меняет выборку во время поиска
- **THEN** устаревший результат не меняет выделение или таблицу

### Requirement: Многострочный редактор ячейки CSV
Приложение SHALL открывать отдельный многострочный редактор текущей редактируемой ячейки по Shift+Enter.

#### Scenario: Подтверждение значения
- **WHEN** пользователь подтверждает текст с переносом строки
- **THEN** приложение меняет только выбранную ячейку одной операцией Undo
- **AND** Save и Export сохраняют перенос внутри поля CSV

#### Scenario: Отмена диалога
- **WHEN** пользователь нажимает Escape или Cancel
- **THEN** значение и история правок не меняются

### Requirement: Управление столбцами CSV
Приложение SHALL позволять скрывать столбцы из заголовка, находить столбцы по имени и возвращать их в представление. В представлении SHALL оставаться хотя бы один видимый столбец.

#### Scenario: Изменение и восстановление раскладки
- **WHEN** пользователь перетаскивает столбец и затем сохраняет и открывает сессию
- **THEN** выборка сохраняет видимость и порядок столбцов
- **AND** экспорт следует этому порядку, а Save сохраняет исходный порядок файла и применяет правки к нужным ячейкам

### Requirement: Быстрый фильтр из ячейки CSV
Приложение SHALL предлагать в контекстном меню ячейки точный фильтр «равно» или «не равно» её текущему значению с учётом несохранённых правок.

#### Scenario: Единая выборка
- **WHEN** пользователь применяет быстрый фильтр
- **THEN** условие применяется ко всему CSV и учитывается при unique и экспорте
- **AND** условие показывается отдельно в Selection, откуда его можно удалить, и сохраняется в сессии

#### Scenario: Пустое значение
- **WHEN** пользователь фильтрует по пустой ячейке
- **THEN** сравнение отличает пустые ячейки от буквального текста NULL
- **AND** «не равно» возвращает строки, для которых точное сравнение «равно» не выполняется

### Requirement: Pin CSV columns

The application SHALL let users pin or unpin a visible CSV column from its header menu. Pinning SHALL display that column on the left without changing the order of saved or exported columns.

#### Scenario: Scroll with pinned columns

- **WHEN** the user pins a column and scrolls the table horizontally
- **THEN** the pinned area remains at the left and the other columns scroll
- **AND** vertical scrolling keeps both areas on the same rows

#### Scenario: Restore pinned column settings

- **WHEN** the user saves and restores a document or workspace session
- **THEN** each tab restores its pins by column name
- **AND** an older session without pin settings opens with no pins

### Requirement: Inspect a CSV record

The application SHALL provide a read-only view of the current CSV row as field and value pairs.

#### Scenario: Inspect the current selection

- **WHEN** the user opens Record View with a current row in the CSV table
- **THEN** the dialog shows the row number in the current selection and each visible field in table order
- **AND** it shows current cell values including unsaved edits and multiline text
- **AND** opening it does not load other rows or alter the table

### Requirement: Transpose a selected CSV range

The application SHALL provide a read-only transposed view of a selected rectangular range with at most 10,000 cells, without reading further CSV rows.

#### Scenario: Inspect a range

- **WHEN** the user opens Transpose Selection for a contiguous range
- **THEN** the dialog shows fields vertically in current header order and records horizontally with selection-relative row labels
- **AND** values include unsaved edits
- **AND** the original selection, data and export are unchanged

#### Scenario: Reject an excessive or disjoint selection

- **WHEN** the selection contains more than 10,000 cells or multiple rectangles
- **THEN** the application explains the limit and does not create a transposed table

### Requirement: Preview saved CSV text

The application SHALL let users switch between the table and a read-only preview of the saved source text using the file format encoding.

#### Scenario: Inspect source text

- **WHEN** the user selects Text
- **THEN** at most 128 Ki characters are read in the background
- **AND** the view identifies the saved source and discloses truncation
- **AND** it explains that filters and unsaved table edits are not represented

#### Scenario: Return to the table

- **WHEN** the user selects Table
- **THEN** the existing table state and unsaved edits remain intact
- **AND** pending text reads cannot replace the table

### Requirement: Copy ranges in selectable formats

The application SHALL provide Copy As TSV, CSV, JSON and Markdown for selected buffered cells, using visible column order and current edits. Standard Copy SHALL remain TSV.

#### Scenario: Copy structured values

- **WHEN** the user chooses a Copy As format
- **THEN** CSV/TSV quote delimiters and newlines, JSON retains null values, and Markdown escapes cell content
- **AND** only the selected range is copied without reading more rows

#### Scenario: Clipboard copy is too large

- **WHEN** the range exceeds 10,000 cells or the output exceeds 4 Mi UTF-8 bytes
- **THEN** the application warns and leaves the clipboard unchanged

### Requirement: Export the selection as JSON or Markdown

The application SHALL stream the full current CSV selection to a UTF-8 JSON or Markdown file, including filters, sorting, visible column order and unsaved edits.

#### Scenario: Export unloaded rows

- **WHEN** the user exports a selection larger than the preview buffer
- **THEN** all matching rows are written in selection order using bounded output batches
- **AND** JSON preserves nulls and Markdown escapes cell content

#### Scenario: Cancel or fail an export

- **WHEN** the export is cancelled, fails, or the source revision changes
- **THEN** the previous destination remains intact and temporary output is removed
- **AND** the source CSV and its aliases cannot be overwritten

### Requirement: Compare saved CSV files by key

The application SHALL compare two saved CSV files using one unique nonempty key column and show added, removed and changed rows. Filters and unsaved table edits SHALL not affect this operation.

#### Scenario: Compare compatible files

- **WHEN** the files have matching column names and a valid selected key
- **THEN** exact key and null-safe value comparisons identify all differing records
- **AND** the read-only result shows counts and before/after values in bounded asynchronously loaded pages

#### Scenario: Reject ambiguous keys or incompatible schemas

- **WHEN** either file contains duplicate or empty keys, lacks the key, or has different column names
- **THEN** comparison reports the problem instead of producing ambiguous matches

#### Scenario: Cancel comparison

- **WHEN** the user cancels comparison or closes a result with a pending page read
- **THEN** pending work is cancelled without modifying either source
- **AND** temporary resources are released

### Requirement: Recover unsaved CSV edits

The application SHALL checkpoint committed unsaved edits separately from the source CSV and offer restoration at startup.

#### Scenario: Restore a crashed document

- **WHEN** a valid checkpoint matches the saved source revision and the user chooses Restore
- **THEN** the document restores edits, added and deleted rows, format, view settings and Undo/Redo history
- **AND** the source remains unchanged until explicit Save

#### Scenario: Protect incompatible or active recovery data

- **WHEN** a checkpoint is corrupt, its source is missing or changed, or another live application holds its lock
- **THEN** the application SHALL NOT apply or silently delete that checkpoint

#### Scenario: Save or discard changes

- **WHEN** the user saves the document, returns to the clean state, or explicitly discards edits
- **THEN** the obsolete checkpoint is removed
- **AND** choosing Later at startup keeps recovery data for a later launch

#### Scenario: Recovery storage fails

- **WHEN** a checkpoint cannot be written
- **THEN** the application reports that recovery is unavailable while keeping current in-memory edits

### Requirement: Replace text across the current CSV view

The application SHALL preview and apply literal case-insensitive replacement across all rows and visible columns of the current selection, including unloaded rows and unsaved edits. Preview readiness SHALL depend on completion of the current background task; cancellation, invalidation and a handled backend error SHALL preserve document edits and history.

#### Scenario: Preview and replace

- **WHEN** the user previews replacement of the first occurrence or all occurrences
- **THEN** the preview shows before/after values and counts without changing the document
- **AND** confirmation applies only the prepared snapshot, using the existing filter and sort order
- **AND** Undo reverts the complete replacement as one operation and Redo reapplies it

#### Scenario: Cancel or invalidate a preview

- **WHEN** preparation is cancelled, the replacement options change, or the source or document no longer matches the preview
- **THEN** stale changes SHALL NOT be applied and the original edits remain intact

#### Scenario: Literal replacement semantics

- **WHEN** text contains Unicode, multiple matches, newlines, or an empty replacement
- **THEN** matches use the existing search case rules, inserted text is not searched again, and unrelated or hidden cells remain unchanged

#### Scenario: Pending background preview

- **WHEN** the preview worker has started but has not completed
- **THEN** the application continues processing UI events, cancellation remains available and replacement confirmation stays disabled
- **AND** the document and history remain unchanged

#### Scenario: Late result after cancellation or invalidation

- **WHEN** the user stops a pending preview or changes replacement options before its worker finishes
- **THEN** a late result from that task SHALL NOT populate the active preview or enable confirmation for stale options
- **AND** a subsequent preview can complete and be used normally

#### Scenario: Preview backend error

- **WHEN** the current preview task returns a handled backend error
- **THEN** the dialog exposes an error state, keeps replacement confirmation disabled and preserves document edits and history
- **AND** the user can request another preview without reopening the document

### Requirement: Disk backed edit history

The application SHALL store cell patches and Undo/Redo values on disk, with memory usage independent of the number of cells changed by a bulk replacement.

#### Scenario: Replace millions of cells

- **WHEN** a prepared replacement is applied to a large current selection
- **THEN** the plan SHALL be consumed in bounded batches and published atomically
- **AND** one Undo or Redo SHALL switch the complete operation without loading its cells into RAM
- **AND** filters, sorting, unique, search, Save and export SHALL include the disk backed patches

#### Scenario: Cancel or fail preparation

- **WHEN** preparation is cancelled or disk writing fails
- **THEN** the prior document and its history SHALL remain intact

#### Scenario: Recover disk backed edits

- **WHEN** a recovery checkpoint is written and reopened
- **THEN** patches and history SHALL be saved and restored without materializing all cell values in RAM
- **AND** legacy version 1 checkpoints SHALL remain readable

### Requirement: Keyboard navigation across buffered CSV rows

Arrow, Tab, reverse Tab and page movement SHALL work across buffer boundaries without loading the whole selection; Go to Row SHALL accept a visible column and row.

#### Scenario: Use the grid action

- **WHEN** the user invokes the documented action on the current CSV view
- **THEN** it SHALL follow the contract in GRID_POLISH.md without altering unrelated cells
- **AND** disabled or invalid actions SHALL leave the document unchanged

### Requirement: Explicit bounded CSV selection

The application SHALL provide row, column, extend and shrink selection actions, scoped explicitly to buffered rows; selection SHALL remain bounded and report its size.

#### Scenario: Use the grid action

- **WHEN** the user invokes the documented action on the current CSV view
- **THEN** it SHALL follow the contract in GRID_POLISH.md without altering unrelated cells
- **AND** disabled or invalid actions SHALL leave the document unchanged

### Requirement: Explicit cell editing keyboard contract

Enter, F2 and double click SHALL start editing an editable cell; Enter SHALL confirm one Undo operation and Escape SHALL cancel without changing the document.

#### Scenario: Use the grid action

- **WHEN** the user invokes the documented action on the current CSV view
- **THEN** it SHALL follow the contract in GRID_POLISH.md without altering unrelated cells
- **AND** disabled or invalid actions SHALL leave the document unchanged

### Requirement: Consistent CSV cell context actions

Cell context menus SHALL reuse existing editing actions, preserve a selected range when invoked inside it, select an outside target, and support keyboard invocation.

#### Scenario: Use the grid action

- **WHEN** the user invokes the documented action on the current CSV view
- **THEN** it SHALL follow the contract in GRID_POLISH.md without altering unrelated cells
- **AND** disabled or invalid actions SHALL leave the document unchanged

### Requirement: Cell context shortcut with child editor focus

Shift+F10 and Menu SHALL open the cell actions menu exactly once when focus is in the CSV table or its inline cell editor, including a pinned column. These shortcuts SHALL NOT open the cell menu from unrelated input fields.

#### Scenario: Invoke from an inline editor

- **WHEN** an editable ordinary or pinned cell has an active inline editor and the user invokes Shift+F10 or Menu
- **THEN** the current input SHALL be committed before the cell actions menu opens
- **AND** the committed edit SHALL be reversible with one Undo

#### Scenario: Invoke outside the table

- **WHEN** focus is in the Find input and the user presses Shift+F10
- **THEN** the cell actions menu SHALL NOT open and the CSV SHALL remain unchanged

### Requirement: Opt-in keyboard routing diagnostics

The application SHALL support an opt-in JSONL trace of keyboard codes, native codes, modifiers, focus classes, shortcut ambiguity and cell menu stages. Diagnostics SHALL NOT consume events or record event text, document values or file names. Storage SHALL be bounded to a 1 MiB log and one backup. An unavailable output path SHALL NOT prevent application startup.

#### Scenario: Trace keyboard menu routing

- **WHEN** CSV_WORKBENCH_KEY_LOG names a writable file and the user sends Shift+F10
- **THEN** delivered Qt events and any shortcut/menu invocation SHALL be logged with focus and receiver classes
- **AND** absence of a delivered key event SHALL NOT be reported as a proven QAction failure

#### Scenario: Diagnostics disabled

- **WHEN** CSV_WORKBENCH_KEY_LOG is unset
- **THEN** the application SHALL NOT install a keyboard trace or create a trace file

### Requirement: Verify the actual cell actions popup

Keyboard menu regression tests SHALL verify the real active and visible QMenu, including pinned cells and inline editors. A main-window screenshot without the popup SHALL NOT by itself establish a keyboard routing failure.

#### Scenario: Open the real popup

- **WHEN** Shift+F10 is delivered to an ordinary or pinned cell or its inline editor
- **THEN** a visible QMenu SHALL become the active popup exactly once
- **AND** the trace SHALL record request, valid target, opening and closing in order

### Requirement: Complete cell values across the current view
The application SHALL offer Complete Value and Ctrl+Space in ordinary and pinned cell editors. Suggestions SHALL be distinct non-NULL values from the same column of the full current selection, including unloaded rows and committed unsaved edits. Prefix matching SHALL be literal and case sensitive, including an empty prefix. At most 100 values SHALL be returned in Unicode code point order and truncation SHALL be indicated.

#### Scenario: Complete an edited filtered column
- **WHEN** the user requests completion in a filtered or sorted view with unsaved edits
- **THEN** matching values SHALL include edited and unloaded rows that satisfy the current filters and SHALL exclude deleted or filtered-out rows

### Requirement: Cancellable bounded completion
Completion SHALL run in the background with bounded candidate storage and use the existing operation cancellation mechanism. Closing the editor or changing the prefix or document selection SHALL invalidate its request. Results SHALL NOT be applied to another editor, column, or tab.

#### Scenario: Cancel or supersede a request
- **WHEN** a request is cancelled or its editor, prefix or document changes before completion
- **THEN** the worker SHALL stop cooperatively and its result SHALL NOT open or alter a popup

### Requirement: Completion preserves cell editing history
Accepting a suggestion SHALL only replace editor text. Confirming the cell SHALL create one normal Undo operation; dismissing suggestions SHALL NOT commit a cell edit.

#### Scenario: Accept and undo a suggestion
- **WHEN** a user accepts a suggestion and confirms the cell
- **THEN** one Undo SHALL restore the previous value and Redo SHALL restore the accepted value

### Requirement: Native macOS table accessibility remains valid

Приложение SHALL сохранять валидный accessibility-интерфейс обычной и закреплённой таблицы при чтении выбранных ячеек и смене столбцов. Accessibility MUST оставаться включённой.

#### Scenario: Native client reads selected cells after model changes

- **WHEN** нативный клиент читает строки, выделяет строки и запрашивает выбранные ячейки при смене числа столбцов
- **THEN** интерфейс таблицы остаётся валидным, выбранные ячейки доступны, процесс не завершается

#### Scenario: Standalone macOS build is verified

- **WHEN** собирается автономное приложение macOS
- **THEN** нативная регрессионная проверка выполняется на упакованном Qt, а ошибка блокирует сборку

### Requirement: Column validation rules

Приложение SHALL позволять задать text/integer/number/date/boolean и допустимость NULL для каждого столбца без преобразования значений. Настройки SHALL сохраняться отдельно для каждой вкладки в сессии.

#### Scenario: Invalid buffered value

- **WHEN** значение ячейки не соответствует правилу
- **THEN** таблица подсвечивает её и показывает объяснение ошибки, сохраняя возможность редактировать и сохранять CSV

#### Scenario: Session round trip

- **WHEN** сессия сохранена и восстановлена
- **THEN** правила и допустимость NULL восстановлены для каждой вкладки, а старые сессии открываются без правил

### Requirement: Full selection validation is cancellable

Приложение SHALL проверять все строки текущей выборки в фоне с учётом правок, добавлений, удалений и настроенных скрытых столбцов; отмена SHALL сохранять таблицу и правки.

#### Scenario: Invalid unloaded edited row

- **WHEN** некорректное значение находится за пределами буфера или внесено правкой
- **THEN** общий счётчик ошибок включает его без загрузки всей выборки в память UI

#### Scenario: Cancel or change during validation

- **WHEN** пользователь отменяет проверку либо меняет выборку, правила или правки
- **THEN** запрос останавливается и его запоздалый результат не отображается как актуальный

### Requirement: NULL differs from empty text

Приложение SHALL различать NULL и пустую строку при чтении, отображении, правках, Undo/Redo, Save и Export.

#### Scenario: Empty value round trip

- **WHEN** NULL и пустая строка сохранены и открыты повторно
- **THEN** пустое поле без кавычек читается как NULL, а заключённое в кавычки пустое поле — как пустая строка, включая CSV с единственным столбцом

### Requirement: Format preview preserves missing and empty values

Предпросмотр формата SHALL показывать незаключённое пустое поле как NULL, а заключённое пустое поле как `""`, используя выбранные разделитель, кодировку, кавычки и наличие заголовка. Переключение настроек SHALL обновлять различие без изменения исходного файла.

#### Scenario: Missing and empty fields

- **WHEN** пользователь открывает образец с пустым полем и заключённым пустым полем
- **THEN** предпросмотр отображает NULL и `""` отдельно, включая одноколоночный файл

#### Scenario: Quoted multiline and truncated input

- **WHEN** поля содержат разделители, удвоенные кавычки, переносы либо последняя запись образца обрезана
- **THEN** полные записи разбираются без потери семантики NULL/empty, а неполная последняя запись не показывается

### Requirement: Cancellable buffered selection aggregates

Приложение SHALL рассчитывать count всех выбранных ячеек, NULL, пустых строк, чисел и пропущенных прочих значений, а также числовые sum, average и min/max для выделения текущего буфера с учётом правок. Числовая арифметика SHALL использовать 38 значащих десятичных цифр; отсутствие чисел SHALL отличаться от числового нуля.

#### Scenario: Mixed edited cells

- **WHEN** выделение содержит числа, текст, NULL, пустые строки и несохранённые правки
- **THEN** каждая выбранная ячейка учитывается один раз, категории считаются отдельно, числовые агрегаты учитывают только числа и правки, источник и Undo не меняются

#### Scenario: Cancel or supersede calculation

- **WHEN** пользователь отменяет фоновый расчёт либо меняет выделение, данные или выборку
- **THEN** старый запрос отменяется и его запоздалый результат не отображается как актуальный

#### Scenario: Shared pinned selection

- **WHEN** пользователь выделяет обычные и закреплённые столбцы отфильтрованной и отсортированной таблицы
- **THEN** агрегаты используют реальные выбранные значения и текущие правки, независимо от позиции исходных строк и столбцов

### Requirement: Bounded macOS accessible CSV viewport

On macOS the application SHALL expose visible CSV cells, their values, coordinates, selection and focus through a bounded accessible viewport, retaining keyboard navigation and native editor access without enumerating all buffered cells or disabling Accessibility.

#### Scenario: Wide selected buffer
- **WHEN** an accessibility client traverses a 200-row, 2000-column CSV buffer with all cells selected
- **THEN** the hierarchy and retained cell cache are bounded by the viewport and the application remains responsive to operation cancellation

#### Scenario: Changed viewport and pinned edits
- **WHEN** the user scrolls, changes columns, resets the model or edits a pinned cell
- **THEN** accessible cells represent valid current indices and values, native editors remain reachable and stale cells do not accumulate

### Requirement: Потоковый предпросмотр широкого CSV

Приложение SHALL открывать и постранично читать CSV шире 2048 столбцов при исходной `Selection()` через стандартный парсер CSV и существующие блоки целевого размера 8 MiB, используя каноническую схему DuckDB `LIMIT 0` и сохраняя бюджет DuckDB 512 MiB. Приложение SHALL закрывать соединение обнаружения схемы перед накоплением страницы. Страница SHALL сохранять порядок строк и столбцов, формат, Unicode и различие NULL/пустой строки без обязательной подготовки полного Parquet и без введения стандартного порога поля 131 072 символа. Этот путь не распространяется на сортировку, фильтрацию, запросы с правками, Save, экспорт, SQL и подготовленные результаты; их широкие варианты не считаются исправленными этим требованием.

#### Scenario: Открытие и страницы широкого источника
- **WHEN** пользователь открывает контрольный CSV из 600 строк и 4000 столбцов размером 242 422 890 байт без преобразований выборки
- **THEN** приложение показывает канонические заголовки и первую страницу без широкой выборки строк DuckDB и без повышения его бюджета
- **AND** последующие страницы и последняя страница сохраняют порядок, данные и корректный признак продолжения

#### Scenario: Формат и значения на границах блоков
- **WHEN** широкий CSV использует выбранные разделитель, кавычки, кодировку или режим без заголовка и содержит Unicode, NULL, пустые строки и многострочные поля
- **THEN** потоковый предпросмотр сохраняет те же имена столбцов и значения при переходах между блоками и страницами

#### Scenario: Отмена потокового предпросмотра
- **WHEN** пользователь отменяет чтение широкой страницы
- **THEN** приложение прекращает обработку с проверкой отмены на границах блоков, не выдаёт частичную страницу и освобождает ресурсы чтения и временного декодирования
- **AND** исходный CSV остаётся неизменным

#### Scenario: Граница применения
- **WHEN** источник имеет не более 2048 столбцов либо запрос использует преобразованную `Selection()` или отдельный путь правок
- **THEN** применяется существующий путь выполнения без повышения бюджета DuckDB
- **AND** успешное открытие широкого исходника не заявляется гарантией выполнения его сортировки, правок или Save

### Requirement: Операции всей широкой выборки через дисковое хранение

Приложение SHALL выполнять фильтрацию, сортировку и постраничное чтение источников шире 2048 столбцов без полной широкой проекции DuckDB, сохраняя производственный бюджет DuckDB 512 MiB. Полные строки SHALL храниться на диске, а сортировка SHALL использовать необходимые ключи и стабильный идентификатор строки. Результат SHALL учитывать все строки, включая неподгруженные, правки и структурные изменения, сохраняя существующие AND/OR, точные условия фильтра, несколько ключей, NULL last и обработку Unicode.

#### Scenario: Сортировка полного результата и равные ключи
- **WHEN** пользователь сортирует широкий CSV по нескольким столбцам
- **THEN** страницы показывают полные значения строк в порядке ключей по всему CSV
- **AND** NULL располагается последним, а равные ключи сохраняют исходный порядок строк

#### Scenario: Правка неподгруженной строки меняет выборку
- **WHEN** снимок правок изменяет значение фильтра или сортировки в строке за пределами загруженного буфера
- **THEN** запрос учитывает эффективное значение и возвращает стабильный идентификатор исходной строки
- **AND** добавленные строки участвуют в результате, удалённые исключаются, Undo/Redo восстанавливает соответствующую версию

### Requirement: Сохранение и экспорт широкого документа

Приложение SHALL сохранять все эффективные строки и исходные столбцы широкого CSV независимо от текущего фильтра, сортировки и видимых столбцов. Экспорт SHALL применять текущую выборку и выбранный порядок столбцов ко всем подходящим строкам. Оба пути SHALL сохранять настройки формата, Unicode и различие NULL/пустой строки; отмена, изменение ревизии или ошибка записи SHALL сохранять прежний файл назначения и освобождать ресурсы операции. Save SHALL сохранять существующие права назначения.

#### Scenario: Save при активном фильтре
- **WHEN** пользователь сохраняет широкий документ с правками, скрытыми текущим фильтром или выбором столбцов
- **THEN** сохранённый CSV содержит все эффективные строки и исходные столбцы в исходном порядке
- **AND** отдельный экспорт содержит только текущую выборку с её сортировкой и выбранными столбцами

#### Scenario: Отмена или изменение источника перед публикацией
- **WHEN** запись широкого CSV отменена либо ревизия источника изменилась до заключительной проверки
- **THEN** приложение не заменяет существующий файл назначения
- **AND** незавершённые временные данные освобождаются

### Requirement: Потребители эффективной широкой выборки

Unique, поиск, автодополнение, замена и проверка значений SHALL использовать эффективную широкую выборку с правками и фильтрами без скрытой полной проекции DuckDB. Unique SHALL вычислять частоты по всей выборке и сохранять различие NULL/пустой строки. Эти операции SHALL сохранять существующие ограничения выдачи, фонового выполнения и отмены. Независимые backend сравнения файлов и редактора SQL не входят в это требование.

#### Scenario: Unique и поиск после правок
- **WHEN** пользователь запускает unique или поиск по широкому документу с фильтрами и несохранёнными правками
- **THEN** операция учитывает неподгруженные, добавленные и изменённые строки и исключает удалённые
- **AND** частоты и найденные позиции соответствуют текущей выборке

#### Scenario: Отмена тяжёлой операции
- **WHEN** пользователь отменяет операцию широкой выборки
- **THEN** операция прекращается по существующему токену отмены и не публикует частичный результат
- **AND** исходный CSV остаётся неизменным

### Requirement: Изоляция отображения производных результатов от правок CSV

Приложение SHALL показывать производные результаты unique, SQL и сравнения файлов без повторного наложения правок исходного CSV по координатам результата. Исходная таблица SHALL сохранять правильное отображение своих правок при временной блокировке редактирования. Переключение представления SHALL сохранять историю документа и Undo/Redo.

#### Scenario: Unique после правки и сохранения
- **WHEN** пользователь изменил ячейку, сохранил документ через Save As и открыл unique
- **THEN** каждая ячейка unique показывает значение результата группировки
- **AND** совпадение номера строки или столбца с прежней правкой не меняет результат

#### Scenario: Возврат к исходной таблице
- **WHEN** пользователь возвращается из производного результата к CSV
- **THEN** исходная таблица показывает эффективные значения по стабильным адресам исходных ячеек
- **AND** история правок, Undo/Redo и состояние сохранения не теряются

#### Scenario: Фоновая операция временно запрещает редактирование
- **WHEN** исходная таблица временно блокирует редактирование во время фоновой операции
- **THEN** её видимые ячейки продолжают учитывать правки документа

### Requirement: Ограниченная подготовка схемы широкого CSV

Получение схемы и статистики широкого CSV SHALL сохранять ограниченный объём памяти до выбора потокового backend. Увеличение числа строк SHALL NOT приводить к полной широкой материализации только ради заголовков. Канонические имена столбцов, выбранный формат, отмена и неизменность исходного файла SHALL сохраняться.

#### Scenario: Открытие более длинного широкого файла
- **WHEN** пользователь открывает контрольный CSV 6000 × 4000 размером 2 469 773 890 байт
- **THEN** получение схемы, отображение страниц и подсчёт 6000 строк завершаются при бюджете DuckDB 512 MiB
- **AND** приложение использует потоковый широкий backend и не изменяет исходный файл

#### Scenario: Отмена подготовки
- **WHEN** пользователь отменяет получение метаданных или подсчёт строк
- **THEN** операция прекращается по существующему токену отмены
- **AND** незавершённые данные не публикуются и ресурсы освобождаются

### Requirement: Отзывчивость Accessibility при фоновом разборе широкого CSV

Приложение SHALL позволять Cocoa Accessibility читать видимую таблицу и фокус во время фоновых потоковых операций над широким CSV. Фоновый разбор SHALL NOT удерживать доступ к Python callbacks интерфейса до завершения всего файла. Активная отмена SHALL сохранять прежнее представление и исключать публикацию позднего результата.

#### Scenario: Native AX во время обработки
- **WHEN** выполняется реальный worker над широким CSV и Cocoa читает иерархию, фокус и значения видимых ячеек
- **THEN** запрос завершается, пока операция ещё выполняется
- **AND** размер доступной иерархии остаётся ограниченным viewport

#### Scenario: Отмена и продолжение работы
- **WHEN** пользователь отменяет наблюдаемую активную тяжёлую операцию
- **THEN** кнопка отмены возвращается в неактивное состояние, прежняя таблица сохраняется
- **AND** последующая навигация работает без позднего применения отменённого результата

#### Scenario: Локальный поиск фокуса
- **WHEN** текущая видимая ячейка, её редактор или scrollbar владеет фокусом
- **THEN** Accessibility возвращает этот элемент без чтения состояния посторонних ячеек
- **AND** закреплённый pane использует общий клавиатурный фокус, а уход фокуса из таблицы не возвращает старую ячейку

### Requirement: Диагностируемая нативная проверка macOS Intel

Нативная Accessibility-проверка SHALL сообщать начинающиеся и завершённые фазы с немедленным сбросом вывода, чтобы внешний таймаут source- или frozen-процесса указывал последнюю достигнутую фазу. Исправление таймаута macOS Intel SHALL устранять подтверждённую причину, сохраняя реальный Cocoa, проверки QTBUG-149612, ограниченную viewport иерархию, фокус и редактор обычной/закреплённой ячейки, активный настоящий CSV worker и его отмену. Пропуск проверки, offscreen, retry или одно лишь увеличение таймаута SHALL NOT считаться исправлением.

#### Scenario: Подпроцесс прерван внешним таймаутом
- **WHEN** source- или frozen-процесс не завершает очередную фазу нативной проверки до внешнего таймаута
- **THEN** журнал содержит сброшенное сообщение о начале этой фазы и ранее завершённых фазах
- **AND** таймаут остаётся ошибкой проверки, а не успешным результатом

#### Scenario: Source и автономная сборка Intel проверены
- **WHEN** принимается исправление таймаута macOS Intel
- **THEN** source-проверка и запуск `--accessibility-smoke-test` упакованного executable проходят с сохранёнными нативными проверками
- **AND** автономные сборки того же итогового коммита проходят на Windows, Linux, macOS Intel и Apple Silicon
- **AND** обе macOS выполняют frozen Cocoa smoke, ошибка которого блокирует сборку

### Requirement: Ограниченная обработка смены выделения macOS

Основная и закреплённая CSV-таблицы на macOS SHALL обрабатывать смену диапазонного выделения без разворачивания всех выбранных или снятых ячеек только ради первого индекса. Базовая перерисовка, фактическое выделение, фокус и ограниченные Accessibility-уведомления SHALL сохраняться. Другие ОС SHALL сохранять обычный обработчик Qt.

#### Scenario: Полное выделение заменяется одной ячейкой
- **WHEN** пользователь выделяет буфер 200 × 2000 целиком, затем оставляет одну ячейку при общей selection model основной и закреплённой таблиц
- **THEN** переход не вызывает `flags` для всех 400 000 ячеек через разворачивание диапазонов Qt
- **AND** выделение и его отображение соответствуют новой ячейке, а native Accessibility остаётся работоспособной

### Requirement: Операции SQL и сравнения широких сохранённых CSV

SQL и сравнение SHALL обрабатывать контрольные CSV шириной 4000 столбцов без полной материализации широкого файла в памяти Python или повышения бюджета DuckDB 512 MiB. SQL SHALL сохранять один SELECT диалекта DuckDB по всему сохранённому источнику, повторное чтение csv_data и запрет произвольного внешнего доступа. Сравнение SHALL сохранять уникальные непустые ключи, точные NULL-safe значения, сортировку по ключу, категории отличий и ограниченные страницы результата.

#### Scenario: SQL обрабатывает строки за пределами предпросмотра
- **WHEN** пользователь выполняет контрольную агрегацию, сортировку узкой проекции, CTE или SELECT * по широкому сохранённому CSV
- **THEN** запрос учитывает весь файл, а показываются не более 200 строк с признаком продолжения
- **AND** канонические столбцы, текстовые значения, Unicode, NULL и пустые строки сохраняются
- **AND** чтение файлов вне точного списка подготовленных внутренних порций и изменяющие запросы остаются запрещёнными

#### Scenario: Сортировка тысяч выходных столбцов
- **WHEN** пользователь выполняет SELECT * с ORDER BY ключевого столбца на контрольных источниках 600 × 4000 и 6000 × 4000
- **THEN** предпросмотр содержит первые 200 строк отсортированного полного источника при бюджете DuckDB 512 MiB
- **AND** данные за пределами предпросмотра влияют на результат, а признак продолжения вычисляется по 201-й строке
- **AND** время, пик RSS всего процесса и наблюдаемый временный диск измеряются отдельно

#### Scenario: Ограничение предпросмотра сохраняет семантику SQL
- **WHEN** запрос содержит CTE, выражения или несколько ключей ORDER BY, NULLS FIRST/LAST, собственные LIMIT и OFFSET
- **THEN** предпросмотр совпадает с первыми 200 строками результата полного пользовательского запроса
- **AND** лимит предпросмотра не заменяет пользовательский LIMIT, не теряет OFFSET и сохраняет типы и порядок выходных столбцов

#### Scenario: Ленивый источник сохраняет границы SQL sandbox
- **WHEN** csv_data представлен внутренними Parquet-порциями текущего CSV
- **THEN** разрешены только их точные абсолютные пути при отключённом внешнем доступе и заблокированной конфигурации
- **AND** исходный CSV, посторонний Parquet и glob не могут читаться пользовательским SQL
- **AND** представление остаётся ленивым и не материализует весь источник при создании

#### Scenario: Произвольный SQL достигает лимита ресурсов
- **WHEN** промежуточные данные произвольного SELECT превышают бюджет движка
- **THEN** операция может завершиться ошибкой ресурсов без публикации частичного результата
- **AND** временные файлы удаляются, а исходный CSV остаётся неизменным

#### Scenario: Широкое сравнение и повторное чтение результата
- **WHEN** сравниваются два широких CSV с одинаковыми именами столбцов и уникальным непустым ключом
- **THEN** Added, Removed и Changed вычисляются точно независимо от порядка столбцов и строк
- **AND** результат сортируется по ключу и читается страницами, включая неподгруженные строки
- **AND** ширина результата учитывается при выборе безопасного backend

### Requirement: Отмена и ресурсы широких SQL и сравнения

Операции SHALL оставаться отменяемыми во время чтения и исполнения, освобождать временные ресурсы при отмене/ошибке и сохранять исходные CSV. Диалоги результатов SHALL использовать ограниченную видимой областью Accessibility-иерархию. Приёмка SHALL содержать воспроизводимые время, пик RSS и наблюдавшийся временный диск на двух размерах широкого CSV.

#### Scenario: Отмена начавшейся операции
- **WHEN** отмена запрошена после фактического начала чтения или запроса/слияния
- **THEN** операция завершается CancelledError без частичного результата и оставшихся временных payload
- **AND** исходники остаются неизменными, а поздний результат не подменяет текущую таблицу

#### Scenario: Широкий результат доступен без полной AX-таблицы
- **WHEN** открывается диалог SQL или сравнения с тысячами столбцов
- **THEN** Accessibility использует существующую ограниченную иерархию видимых ячеек
- **AND** результат остаётся read-only, а страницы сравнения сохраняют своё поведение

### Requirement: Browse immutable full SQL results

The application SHALL execute one read-only SELECT over the saved CSV and retain its complete ordered result on disk, preserving SQL types, NULL, empty text, Unicode, user LIMIT and OFFSET. A separate result tab SHALL load bounded pages smoothly without repeating the source query or modifying the CSV. Closing a tab SHALL cancel its jobs, reject late results and release temporary storage after active readers finish. Existing CSV sessions SHALL preserve their file-only semantics.

#### Scenario: Browse beyond the preview cap

- **WHEN** a query returns more than 200 rows and the user scrolls past the initially loaded rows
- **THEN** the tab loads further rows of the same immutable result with a bounded GUI buffer

### Requirement: Search and export the complete SQL result

The application SHALL provide cancellable background literal case-insensitive search and CSV, JSON and Markdown export over all SQL result rows, including unloaded rows. Export SHALL preserve row/column order, reject the source CSV as a destination and publish atomically; cancellation SHALL preserve an existing destination. The source sandbox, DuckDB budget and bounded wide-sort path SHALL remain enforced.

#### Scenario: Cancel export or search

- **WHEN** the user cancels an active search or full-result export
- **THEN** the tab remains usable, no stale match is applied and an existing destination is unchanged

### Requirement: Виртуальный диапазон всей текущей выборки

Приложение SHALL представлять выбранный диапазон глобальными позициями текущей эффективной выборки и именами видимых столбцов, сохраняя его при смене буфера. Подсчёт, агрегаты, экспорт и массовые fill/clear SHALL учитывать все строки диапазона, включая неподгруженные и несохранённые правки, без хранения всех выбранных ячеек в RAM.

#### Scenario: Диапазон за пределами буфера
- **WHEN** пользователь выделяет диапазон, пересекающий несколько порций текущей выборки, и прокручивает таблицу
- **THEN** глобальные границы и выбранные поля сохраняются независимо от вытеснения строк буфера
- **AND** агрегаты и экспорт используют весь диапазон в текущем порядке выборки

#### Scenario: Вся выборка с правками
- **WHEN** пользователь выбирает все строки либо весь видимый столбец отфильтрованного CSV
- **THEN** число строк определяется всей эффективной выборкой с правками, вставленными и удалёнными строками
- **AND** выбранный диапазон не ограничивается числом подгруженных строк или размером исходного CSV до фильтра

#### Scenario: Точные значения и формат экспорта
- **WHEN** диапазон содержит NULL, пустой текст, Unicode или значения с разделителями и кавычками
- **THEN** агрегаты различают NULL/empty и используют общую числовую семантику
- **AND** экспорт сохраняет выбранный порядок столбцов и настройки формата с точными значениями

#### Scenario: Одна массовая правка
- **WHEN** пользователь заполняет или очищает диапазон после фильтрации и сортировки
- **THEN** приложение изменяет соответствующие исходные ячейки по стабильным идентификаторам строк
- **AND** весь подтверждённый пакет образует одну операцию Undo/Redo и хранится на диске
- **AND** очистка до NULL отличается от заполнения пустой строкой

#### Scenario: Отмена и ошибка
- **WHEN** пользователь отменяет операцию во время чтения или записи либо происходит ошибка
- **THEN** неподтверждённый пакет не применяется, транзакция правок откатывается, а временные читатели и собственные результаты освобождаются
- **AND** отменённый или ошибочный экспорт не заменяет прежний файл назначения и не меняет исходный CSV

#### Scenario: Устаревший диапазон или результат
- **WHEN** меняются источник, фильтр, сортировка, раскладка, история правок или документ во время работы
- **THEN** приложение инвалидирует прежний диапазон и не публикует результат в новый контекст
- **AND** выход границ за текущую выборку отклоняется целиком

### Requirement: Review unsaved CSV changes against the saved document
Приложение SHALL показывать изменения всего документа относительно последнего сохранённого состояния, включая неподгруженные строки и правки вне текущего фильтра. Сохранённый снимок MUST оставаться доступным после Undo и новой ветки истории и восстанавливаться вместе с несохранёнными правками после сбоя.

#### Scenario: Effective values and row presence
- **WHEN** пользователь открывает обзор изменённого документа
- **THEN** обзор показывает значения изменённых ячеек до и после, различает NULL и пустую строку и показывает добавленные и удалённые строки
- **AND** правка, совпавшая с сохранённым эффективным значением, не создаёт запись
- **AND** две отсутствующие строки не создают записи скрытых изменений ячеек

#### Scenario: Bounded cancellable review
- **WHEN** документ содержит массовые несохранённые правки
- **THEN** подготовка выполняется в фоне с отменой, полный обзор хранится на диске, а диалог показывает не более 100 записей и 1000 символов каждого значения
- **AND** отмена и ошибки закрывают потоки и удаляют временное хранилище без изменения документа

### Requirement: Revert reviewed CSV changes as one Undo operation
Приложение SHALL позволять вернуть выбранные записи обзора или все записи одной операцией Undo. Возврат MUST сохранять все посторонние правки и полные значения, даже если их представление было обрезано.

#### Scenario: Selective cell and row revert
- **WHEN** пользователь возвращает выбранные ячейки
- **THEN** только эти ячейки получают сохранённые значения, а остальные правки остаются
- **WHEN** пользователь возвращает удаление строки
- **THEN** строка восстанавливается с сохранением существующих правок её ячеек
- **WHEN** пользователь возвращает добавление новой строки
- **THEN** новая строка исчезает без изменения других строк

#### Scenario: Stale or cancelled revert
- **WHEN** после подготовки изменились текущие правки или ревизия исходного CSV либо пользователь отменил операцию
- **THEN** приложение не публикует устаревший результат и не добавляет частичную операцию Undo

#### Scenario: Go to the original cell
- **WHEN** пользователь выбирает переход к изменённой ячейке либо добавленной строке
- **THEN** приложение использует стабильный идентификатор исходной строки и исходный столбец для поиска позиции в текущей выборке
- **AND** для удалённой строки переход недоступен

### Requirement: Редактируемая панель текущей записи

Приложение SHALL показывать текущую запись в немодальной панели с поиском по полям и значениям, виртуальным отображением широких строк и ограниченной по видимой области Accessibility-иерархией на macOS. Панель SHALL использовать текущие значения документа, различать NULL и пустую строку и передавать правки через общий путь редактирования ячеек и Undo/Redo.

#### Scenario: Просмотр и поиск поля широкой записи
- **WHEN** пользователь открывает панель текущей записи CSV с 4000 столбцами и вводит часть имени поля или значения
- **THEN** панель показывает совпавшие поля текущей записи, сохраняя точные значения и соответствие исходным столбцам
- **AND** панель хранит только текущую запись и не создаёт отдельный QWidget-редактор для каждого поля
- **AND** основная таблица остаётся доступной

#### Scenario: Правка после фильтра и сортировки
- **WHEN** пользователь изменяет значение поля текущей отфильтрованной и отсортированной записи
- **THEN** приложение изменяет соответствующую исходную ячейку через обычный механизм документа
- **AND** таблица и панель показывают принятое значение, а общий Undo/Redo отменяет и повторяет правку
- **AND** ошибка применения правки не оставляет в панели неподтверждённого значения

#### Scenario: NULL и пустая строка
- **WHEN** поле содержит NULL или пустую строку либо пользователь выбирает Set NULL / Set Empty
- **THEN** панель различает отсутствующее значение и пустой текст и передаёт None или пустую строку без смешения

#### Scenario: Переход между записями
- **WHEN** пользователь выбирает Previous или Next
- **THEN** приложение переходит к соседней строке текущей выборки, при необходимости подгружая её вне текущего буфера
- **AND** панель обновляется текущими значениями модели и не меняет фильтры или сортировку

#### Scenario: Старый редактор при смене контекста
- **WHEN** запись, страница, вкладка или модель меняется при незавершённом редактировании поля
- **THEN** старый редактор закрывается без применения текста к новому контексту
- **AND** запоздалый commit прежнего редактора не изменяет другую запись

#### Scenario: Результат только для чтения
- **WHEN** панель показывает unique или временно недоступный для редактирования документ
- **THEN** значения доступны для просмотра и поиска, а редактирование и действия изменения NULL/empty заблокированы

### Requirement: Structured CSV cell value editor
Редактор значения по Shift+Enter SHALL предлагать режимы Text, JSON и XML с подсветкой синтаксиса и явными командами проверки и форматирования. Выбор режима, открытие, Save и Export MUST NOT автоматически форматировать текст или запрещать обычное значение из-за синтаксической ошибки JSON/XML.

#### Scenario: Explicit validation and formatting
- **WHEN** пользователь проверяет некорректный JSON или XML
- **THEN** редактор показывает ошибку с позицией, не меняет текст и разрешает сохранить его как обычное значение
- **WHEN** пользователь явно форматирует корректное значение
- **THEN** JSON сохраняет числа, повторяющиеся ключи и строковые токены, а XML сохраняет текстовые пробелы, атрибуты, комментарии, CDATA и `xml:space`

#### Scenario: Confirming or cancelling a structured edit
- **WHEN** пользователь подтверждает изменённое значение доступной для редактирования ячейки
- **THEN** приложение применяет одну правку через существующий Undo/Redo
- **WHEN** пользователь нажимает Escape или Cancel либо исходная ячейка устарела
- **THEN** модель и история правок не меняются

#### Scenario: NULL and empty text
- **WHEN** исходная ячейка содержит NULL или пустую строку
- **THEN** редактор различает эти состояния и сохраняет их при подтверждении без изменений
- **AND** переключатель NULL позволяет явно выбрать отсутствие значения или обычный текст

#### Scenario: Bounded local XML processing
- **WHEN** пользователь проверяет или форматирует XML с DTD, внешними либо объявленными сущностями
- **THEN** редактор отклоняет структурную обработку без чтения файлов или сети
- **WHEN** значение превышает ограничение размера или глубины
- **THEN** редактор сообщает ограничение и сохраняет возможность редактировать исходный текст без структурной обработки

### Requirement: Close disk result statements before releasing storage

Приложение SHALL явно закрывать незавершённые SQLite cursors и вложенные генераторы при нормальном завершении, досрочном закрытии, отмене или ошибке чтения дискового результата. Закрытие statement SHALL предшествовать закрытию connection, освобождению reader lease и удалению собственного временного результата, даже если исключение и его traceback продолжают существовать. Ошибки удаления SHALL NOT подавляться вместо корректного закрытия ресурсов.

#### Scenario: Cancel a wide selection operation with retained traceback

- **WHEN** агрегаты, fill или export виртуального выделения отменяются после начала реального чтения широкого SQLite-результата
- **AND** future или диагностический код удерживают исключение, traceback и cursor
- **THEN** cursor закрывается до удаления собственного результата
- **AND** отмена возвращается как отмена без ошибки открытого файла на Windows
- **AND** исходный CSV, активные правки и прежний файл экспорта остаются неизменными

#### Scenario: Cancel a direct wide reader

- **WHEN** чтение страницы, потока строк или значений WideResult прерывается отменой либо закрытием генератора
- **THEN** его SQLite cursor закрывается независимо от времени жизни Python frame
- **AND** владельцу разрешено очистить временный результат после завершения читателя

#### Scenario: Release a cancelled SQL snapshot reader

- **WHEN** отменённый либо досрочно закрытый читатель полного SQL-результата завершает свой reader lease
- **THEN** SQLite cursor уже закрыт
- **AND** запрошенное закрытие snapshot удаляет scratch после последнего активного читателя без удержанного файлового дескриптора

#### Scenario: Cancel preparing a selected revert

- **WHEN** подготовка выборочного Revert отменяется после начала чтения дискового плана изменений
- **THEN** cursor плана и генератор изменений закрываются до возврата исключения
- **AND** транзакция новых правок откатывается, активный snapshot не меняется и план можно закрыть без ошибки открытого файла

### Requirement: Reveal the SQL navigation target

После Go to Row или успешного поиска приложение SHALL показывать выбранную ячейку SQL-результата внутри видимой области таблицы, включая переходы в неподгруженные страницы и из конца результата в начало. Обновление scrollbar SHALL сохранять внутреннюю синхронизацию прокрутки Qt и SHALL NOT запускать рекурсивную подгрузку страниц во время применения страницы.

#### Scenario: Navigate to the last row in an unloaded page

- **WHEN** пользователь переходит к последней строке SQL-результата за пределами текущего буфера
- **THEN** нужная страница загружается с прежним ограничением буфера
- **AND** выбранная ячейка видна без дополнительной стрелки или прокрутки

#### Scenario: Find a match in the first page from the last page

- **WHEN** поиск из последнего буфера находит ячейку первой страницы результата
- **THEN** приложение показывает найденную ячейку внутри viewport
- **AND** сообщение Match found соответствует видимой выбранной ячейке

### Requirement: Read CSV records with mixed line endings consistently

Приложение SHALL открывать корректные CSV с CR, LF и CRLF в качестве окончаний записей, включая их сочетание в одном файле и режим без заголовка. Предпросмотр, схема, постраничное чтение, подсчёт и операции всей выборки SHALL согласованно определять записи и столбцы. Переводы строк внутри заключённых в кавычки полей SHALL сохраняться как содержимое значения. Чтение SHALL сохранять Unicode, различие NULL и пустой строки, пользовательские разделитель и кавычки, ограниченную память и отмену, не изменяя исходный файл.

#### Scenario: Open a headerless CSV containing different record terminators

- **WHEN** CSV без заголовка содержит записи с CR, LF и CRLF и заключённые в кавычки поля с переносами строк
- **THEN** предпросмотр и основная таблица показывают одинаковые записи без потери первой строки
- **AND** схема, подсчёт и выборка используют те же значения и канонические имена столбцов

#### Scenario: Preserve custom format and nullable values

- **WHEN** смешанные окончания строк встречаются в CSV с пользовательскими разделителем и кавычками, Unicode, NULL и пустым текстом
- **THEN** все пути чтения сохраняют эти значения и переводы строк внутри полей
- **AND** исходный файл не изменяется

#### Scenario: Mixed record endings appear beyond schema sampling

- **WHEN** смешанные окончания появляются после ограниченного образца схемы
- **THEN** полное чтение, сортировка и unique сохраняют все записи и их значения
- **AND** обычные UTF-8-файлы не требуют полного предварительного сканирования ради первой страницы

#### Scenario: Keep strict validation and cancellation

- **WHEN** корректное смешанное окончание требует временной нормализации или встречается повреждённая запись
- **THEN** приложение сохраняет строгую проверку кавычек и ширины записи
- **AND** отмена и ошибки удаляют временные файлы и сохраняют прежний файл назначения

### Requirement: Show complete SQL result row numbers

Приложение SHALL выделять вертикальному заголовку SQL-результата ширину полного максимального номера строки с учётом текущего стандартного шрифта и отступов Qt. Длинные номера SHALL оставаться полностью видимыми при дальней навигации и смене ограниченного буфера. Вычисление ширины SHALL NOT требовать чтения или материализации всех строк SQL-результата.

#### Scenario: Show the last row number in a large SQL result

- **WHEN** пользователь переходит к последней строке результата на 5 или 20 млн строк
- **THEN** заголовок показывает полный номер целевой строки
- **AND** выбранная ячейка остаётся видимой при прежнем ограничении буфера

#### Scenario: Keep sufficient width while replacing the buffer

- **WHEN** пользователь возвращается из конца SQL-результата в начало или пересекает границу загруженной страницы
- **THEN** ширина заголовка остаётся достаточной для максимального номера результата
- **AND** приложение не читает весь результат ради размера заголовка

### Requirement: Preserve cancellation across DuckDB query startup

Приложение SHALL сохранять отмену тяжёлой операции, если она пришла после последней проверки токена и до фактического старта DuckDB-запроса. Отменённая операция SHALL завершаться как отменённая, не публикуя поздний результат или частичный файл. Вспомогательный механизм SHALL существовать только для отменённого активного соединения и завершаться до его закрытия без ожидания worker в UI.

#### Scenario: Cancel between the last check and native execute

- **WHEN** токен отменяется после успешного check, пока следующий native-запрос ещё не начал выполняться
- **THEN** отмена не теряется при старте запроса
- **AND** worker завершает операцию как отменённую

#### Scenario: Finish cancellation before closing the connection

- **WHEN** отменённый контекст завершён или cancel вызван несколько раз
- **THEN** вспомогательный notifier не дублируется и завершается до закрытия соединения
- **AND** interrupt не вызывается на уже закрытом соединении

#### Scenario: Keep ordinary operations unchanged

- **WHEN** операция не отменена или токен отменён до открытия соединения
- **THEN** для неё не создаётся поток повторного прерывания
- **AND** прежние бюджеты движка и атомарная публикация сохраняются

### Requirement: Фильтр столбца по нескольким точным значениям

Приложение SHALL хранить не более одной группы выбранных точных значений для каждого столбца. Значения внутри группы SHALL объединяться через OR с NULL-safe сравнением, группы разных столбцов SHALL объединяться через AND с прежней группой текстовых и точных условий. Режим `match_any` SHALL действовать только внутри прежней группы.

#### Scenario: Несколько значений и независимые условия

- **WHEN** пользователь отмечает значения `new` и `ready` в столбце status и сохраняет действующий фильтр другого столбца
- **THEN** выборка содержит только строки с одним из этих двух точных значений, удовлетворяющие другому фильтру
- **AND** legacy-условия с режимом OR остаются одной группой внутри общего AND
- **AND** таблица, unique и экспорт применяют одинаковый предикат ко всем строкам, включая неподгруженные и несохранённые правки

#### Scenario: NULL, пустая строка и пустой набор

- **WHEN** пользователь выбирает NULL, пустую строку или буквальный текст `NULL`
- **THEN** эти значения SHALL оставаться различимыми при расчёте и применении фильтра
- **AND** применение пустого набора выбранных значений даёт ноль строк
- **AND** отсутствие группы этого столбца не накладывает такого ограничения

### Requirement: Полный список значений столбца с частотами

Приложение SHALL получать значения и их частоты по всем действующим строкам текущей выборки с правками. Для этого расчёта SHALL исключаться только собственная группа `value_filters` выбранного столбца; остальные условия SHALL сохраняться. Результат SHALL читаться детерминированными страницами размером не более 200 значений с ограниченным буфером интерфейса.

#### Scenario: Действующий фильтр того же столбца

- **WHEN** пользователь открывает список значений столбца с собственной группой выбранных значений и текстовым либо быстрым точным условием по тому же столбцу
- **THEN** собственная группа временно не ограничивает список вариантов
- **AND** текстовое либо быстрое точное условие и фильтры остальных столбцов продолжают ограничивать строки расчёта
- **AND** частоты учитывают изменения и добавления строк, исключая удалённые строки

#### Scenario: Поиск и страницы

- **WHEN** пользователь ищет значения или переходит на другую страницу списка
- **THEN** поиск ограничивает варианты списка, сохраняя их частоты по полной выборке расчёта
- **AND** ранее выбранные значения остаются выбранными независимо от видимой страницы и поискового текста
- **AND** NULL и пустая строка имеют различные подписи и различные исходные значения

### Requirement: Отменяемый popup фильтра значений

Приложение SHALL рассчитывать варианты в фоне с отменой и отклонением устаревших ответов. Popup SHALL предлагать отдельные действия Apply и Clear. Закрытие без применения SHALL сохранять прежнюю выборку.

#### Scenario: Применение и очистка

- **WHEN** пользователь нажимает Apply
- **THEN** группа текущего столбца заменяется всеми отмеченными значениями, включая значения вне текущей страницы
- **WHEN** пользователь нажимает Clear
- **THEN** удаляется только группа `value_filters` этого столбца, сохраняя остальные условия

#### Scenario: Отмена и устаревший результат

- **WHEN** во время расчёта пользователь отменяет запрос, закрывает popup либо меняется документ, выборка или снимок правок
- **THEN** интерфейс остаётся отзывчивым и прежний ответ не заменяет актуальные варианты
- **AND** временные ресурсы отменённого, ошибочного или заменённого результата освобождаются
- **AND** отмена расчёта не изменяет текущую выборку и исходный CSV

### Requirement: Сохранение групп значений

Приложение SHALL сохранять группы значений отдельно для каждой вкладки в сессиях и журнале восстановления. Загрузка SHALL проверять форму и типы, отклонять повторяющиеся группы столбцов и значения и сохранять различие NULL и пустой строки.

#### Scenario: Совместимость и восстановление

- **WHEN** загружается single-file session v1, workspace session v2 или recovery v1/v2 с группами значений
- **THEN** группы, порядок значений и пустой выбранный набор восстанавливаются без потери
- **AND** отсутствие поля в старом файле означает отсутствие ограничений значений
- **AND** неверная форма, bool или числа вместо строк, повторяющиеся группы либо значения отклоняются без изменения источника или повреждённого checkpoint

### Requirement: Автодополнение текста SQL по схеме CSV

SQL-редактор SHALL предлагать не более 100 вариантов по явному вызову Ctrl+Space либо Complete SQL, используя только текст SQL и известные имена столбцов. Подсказки SHALL включать `csv_data`, ключевые слова и безопасно экранированные имена столбцов, учитывать префикс и диапазон токена и не читать строки CSV или выполнять запрос.

#### Scenario: Принятие подсказки и Undo

- **WHEN** пользователь вызывает дополнение у имени столбца, в том числе с квалификатором, пробелом, кавычкой или символом вне BMP
- **THEN** принятие заменяет только нужный токен, сохраняет квалификатор и экранирует имя столбца
- **AND** Enter/Tab принимает вариант, Escape закрывает список без вставки
- **AND** одно Undo редактора отменяет вставку без изменения CSV и истории его правок

#### Scenario: Комментарий или литерал

- **WHEN** курсор находится внутри строкового литерала либо SQL-комментария
- **THEN** дополнение не вставляет текст и не предлагает имена столбцов
- **AND** подсказки вне литерала/комментария используют буквальный префикс без учёта регистра

### Requirement: Ограниченная локальная история SQL

Приложение SHALL сохранять точный текст попыток Run локально между запусками и совместно для вкладок. История SHALL содержать не более 50 различных запросов, каждый до 65 536 символов, и не более 1 048 576 символов JSON; повторный запуск того же текста SHALL перемещать его наверх. SQL сверх лимита истории SHALL оставаться доступным для выполнения.

#### Scenario: Повторное использование и управление

- **WHEN** пользователь загружает запись истории в SQL-редактор
- **THEN** текст восстанавливается точно, включая Unicode, кавычки и переносы строк, без автоматического выполнения
- **AND** Remove и Clear History меняют только локальную историю
- **AND** повреждённые настройки не препятствуют открытию редактора, а ошибка записи истории не препятствует Run

#### Scenario: Прежние ограничения выполнения

- **WHEN** пользователь запускает новый либо загруженный запрос
- **THEN** используется прежний фоновый отменяемый SQL backend над `csv_data`
- **AND** сохраняются ограничение одного SELECT и запрет прямого доступа к посторонним файлам
- **AND** попытки с последующей ошибкой или отменой доступны в истории при соблюдении её лимитов

### Requirement: Ограниченный кеш нормализации CSV

Приложение SHALL переиспользовать завершённую строгую нормализацию смешанных CR/LF/CRLF в рамках процесса по пути, ревизии и CsvFormat. Кеш SHALL сохранять не более восьми копий суммарным размером 4 ГиБ, исключать неполные результаты и не удалять копию во время активного чтения. Oversized копии SHALL освобождаться по завершении операции, а кеш SHALL очищаться при завершении процесса.

#### Scenario: Повторные операции и изменение источника

- **WHEN** страница, count, sort, unique либо другая вкладка читает тот же неизменённый CSV в том же формате
- **THEN** используется одна завершённая нормализованная копия без нового полного прохода
- **AND** изменение формата или ревизии исключает повторное использование старой копии
- **AND** изменение ревизии во время операции вызывает ошибку вместо публикации устаревшего результата

#### Scenario: Параллельное чтение и отмена

- **WHEN** несколько операций запрашивают одну отсутствующую копию
- **THEN** нормализация выполняется одним builder, а ожидание можно отменить независимо
- **AND** отмена/ошибка builder не оставляет частичный reusable результат и не блокирует следующий запрос
- **AND** LRU и очистка не удаляют файл до освобождения последнего активного lease

### Requirement: Нормализация без изменения токенов CSV

Нормализатор SHALL строго проверять грамматику и ширину CSV и изменять только окончания записей. Quoted/unquoted empty, Unicode, escape-кавычки и все CR/LF/CRLF внутри поля SHALL сохранять исходные значения; исходный CSV SHALL оставаться неизменным.

#### Scenario: Смешанные окончания и поля

- **WHEN** CSV содержит разные окончания записей и переносы внутри кавычек
- **THEN** все backend пути возвращают одинаковые точные значения, включая NULL и пустую строку
- **AND** malformed grammar/width и отмена не публикуют частичный кеш или экспорт

### Requirement: Дисковые фазы unique с ограниченным бюджетом

Приложение SHALL считать точные distinct/частоты текущей выборки через узкий дисковый staging и отдельные hash partitions, не пересчитывая исходный CSV с правками для каждой части. Group и final sort SHALL использовать отдельные соединения с бюджетом DuckDB 128 МиБ, сохраняя Unicode, NULL/empty, singletons и детерминированный Value NULLS LAST. Общий RSS SHALL измеряться отдельно от бюджета движка.

#### Scenario: Общая семантика разных backend путей

- **WHEN** запускается unique либо список значений фильтра для обычной, изменённой или широкой таблицы
- **THEN** применяются все действующие условия и правки до подсчёта, а в списке фильтра исключается только собственная группа значений
- **AND** равные значения объединяются целиком в одной части, без слияния разных Unicode-строк или NULL с пустой строкой
- **AND** страницы готового результата не выполняют повторную полную сортировку

#### Scenario: Отмена и ошибка диска

- **WHEN** ingestion, group либо final sort отменены или завершились ошибкой
- **THEN** неполный результат не публикуется, прежний output сохраняется и частичный staging удаляется после закрытия соединений
- **AND** следующий запрос может выполняться без зависания или оставшихся файлов/потоков

### Requirement: SQL доступен при несохранённых правках CSV

Приложение SHALL позволять открыть SQL editor при несохранённых правках таблицы. Запрос SHALL читать сохранённый исходный CSV без визуальных фильтров и несохранённых правок, сохраняя текущую выборку и историю Undo/Redo таблицы. Во время подготовки таблицы, сохранения файла или уже запущенного SQL кнопка SHALL оставаться недоступной.

#### Scenario: SQL из изменённой отфильтрованной таблицы

- **WHEN** пользователь изменил ячейку отфильтрованной таблицы и запускает SELECT через SQL editor
- **THEN** запрос видит все подходящие строки сохранённого CSV и исходные значения ячеек
- **AND** текущие фильтры, несохранённые правки и история Undo/Redo таблицы сохраняются
- **AND** исходный CSV не изменяется

#### Scenario: Активная операция сохраняет блокировку запуска

- **WHEN** идёт подготовка таблицы, сохранение CSV или выполнение SQL
- **THEN** кнопка SQL editor остаётся отключённой до завершения соответствующей операции

### Requirement: Порядок фокуса и редактора в Cocoa smoke

Изолированная нативная проверка SHALL пассивно журналировать порядок активации собственного окна, смены фокуса и безопасного обнаружения, закрытия и уничтожения стандартного редактора обычной и закреплённой ячейки. Наблюдение SHALL NOT потреблять события, записывать данные ячеек, пути, заголовки окон или свойства посторонних приложений. Фазы до и после edit/dispatch и собственного cleanup SHALL отличать отсутствие редактора после edit от раннего закрытия обнаруженного редактора при первом dispatch. Запись обнаружения SHALL NOT выдаваться за точное время конструктора. Все assertions, настоящий Cocoa, нативные обходы, активный CSV worker, отмена и внешний лимит 60 секунд SHALL сохраняться.

#### Scenario: Редактор закрылся при доставке событий
- **WHEN** стандартный редактор обнаружен сразу после edit, но закрыт до завершения первого dispatch
- **THEN** журнал упорядоченно показывает обнаружение и закрытие, а проверка отсутствующего видимого редактора остаётся ошибкой
- **AND** собственное закрытие при cleanup имеет отдельную отметку

#### Scenario: Редактор не создан
- **WHEN** edit не создаёт редактор
- **THEN** журнал показывает состояние до/после edit и dispatch без ложного события создания
- **AND** исходный assertion не превращается в успех или retry

#### Scenario: Исключение и позднее уничтожение
- **WHEN** активация либо проверка редактора завершается исключением
- **THEN** observer и сигналы отключаются, а позднее уничтожение не обращается к удалённому Qt объекту и не пишет в закрытый журнал наблюдения

#### Scenario: Историческая причина не воспроизведена
- **WHEN** управляемые регрессии и source/frozen Cocoa проходят без воспроизведения исходной ошибки
- **THEN** отчёт фиксирует результат и ограничения диагностики без заявления об исправлении неизвестной причины

### Requirement: Обнаружение внешнего изменения источника
Приложение SHALL обнаруживать изменение, замену или исчезновение источника открытой CSV/TSV-вкладки и показывать это состояние без автоматического отбрасывания правок, перезагрузки или записи в файл.

#### Scenario: Источник изменён внешним редактором
- **WHEN** метаинформация ревизии открытого источника отличается от принятой ревизии документа
- **THEN** приложение показывает состояние внешнего изменения и предоставляет явную перезагрузку
- **AND** текущая таблица, фильтры, сортировка, несохранённые правки и история Undo/Redo остаются на месте

#### Scenario: Атомарная замена или удаление
- **WHEN** внешний процесс заменяет файл по прежнему пути или удаляет его
- **THEN** приложение обнаруживает смену или отсутствие источника, не закрывая вкладку
- **AND** недоступность файла не приводит к потере текущих правок

#### Scenario: Собственное сохранение
- **WHEN** приложение успешно сохраняет документ и принимает ревизию записанного источника
- **THEN** его собственная принятая ревизия не остаётся отмеченной как внешнее изменение

### Requirement: Явная безопасная перезагрузка CSV
Приложение SHALL перезагружать источник явной отменяемой фоновой операцией, сохраняющей прежний формат, фильтры, сортировку и совместимые настройки представления. Новый результат MUST заменять документ только после успешной подготовки и проверки неизменности ревизии.

#### Scenario: Перезагрузка выборки за пределами буфера
- **WHEN** пользователь перезагружает изменённый CSV, где подходящие строки находятся в том числе за первой порцией
- **THEN** приложение применяет прежние фильтры и все ключи сортировки ко всему новому файлу и показывает первую ограниченную порцию результата
- **AND** прежний формат, видимые столбцы, порядок и закрепление совместимых столбцов сохраняются
- **AND** источник остаётся неизменным, а другие вкладки сохраняют своё состояние

#### Scenario: Незавершённое редактирование ячейки
- **WHEN** пользователь вызывает Reload при открытом редакторе ячейки
- **THEN** приложение предлагает сначала завершить или отменить редактирование
- **AND** не отбрасывает текст редактора и не начинает перезагрузку

#### Scenario: Внешнее изменение во время редактирования
- **WHEN** источник изменился при уже открытом редакторе ячейки и пользователь принимает введённый текст
- **THEN** приложение сохраняет его как локальную правку прежней ревизии с Undo и recovery без повторного чтения источника и переноса на новые строки
- **AND** новые действия редактирования остаются недоступными до принятия новой ревизии

#### Scenario: Конфликтующая фоновая операция
- **WHEN** выполняется запись, SQL-запрос, обзор правок или другая операция, требующая прежний документ
- **THEN** команда Reload недоступна до завершения или отмены этой операции
- **AND** конфликтующая перезагрузка не начинается

#### Scenario: Перезагрузка из Unique
- **WHEN** пользователь успешно перезагружает источник из режима Unique
- **THEN** приложение показывает основную CSV-выборку с прежними фильтрами и сортировкой
- **AND** отдельные SQL-результаты остаются без изменений

#### Scenario: Отказ от потери несохранённых правок
- **WHEN** пользователь вызывает Reload при несохранённых правках и не подтверждает их отбрасывание
- **THEN** приложение оставляет прежние данные, правки и историю Undo/Redo без изменений
- **AND** не перезаписывает внешний источник

#### Scenario: Подтверждённое отбрасывание после успеха
- **WHEN** пользователь явно подтверждает отбрасывание несохранённых правок и новая ревизия успешно подготовлена
- **THEN** приложение принимает новые данные и ревизию, сохраняет настройки выборки и начинает чистую историю документа
- **AND** Undo не переносит правки прежнего источника на новые строки

#### Scenario: Ошибка или отмена подготовки
- **WHEN** перезагрузка отменена либо чтение завершается ошибкой, включая отсутствие файла
- **THEN** прежняя таблица, несохранённые правки и история Undo/Redo сохраняются даже после подтверждения отбрасывания
- **AND** подготовленные временные данные освобождаются и поздний ответ отменённой операции не применяется

#### Scenario: Источник меняется во время перезагрузки
- **WHEN** ревизия источника после подготовки отличается от ревизии перед чтением
- **THEN** приложение сообщает о повторном изменении и не принимает результат из меняющегося источника
- **AND** прежний документ и его правки сохраняются

#### Scenario: Несовместимая схема
- **WHEN** сохранённые условия фильтра, включая пустые, сортировки, типов или представления, включая закрепление, ссылаются на отсутствующие столбцы новой ревизии
- **THEN** приложение сообщает о несовместимости, сохраняя прежние данные и настройки
- **AND** не сбрасывает условия выборки молча
