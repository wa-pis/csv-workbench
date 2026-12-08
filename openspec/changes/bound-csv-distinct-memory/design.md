## Decisions

Подготовка значения/правок/фильтров выполняется один раз в narrow Parquet. Обычный и editable narrow distinct материализуют эффективный столбец общим native ingestion, с пустым overlay для файла без правок. Wide использует уже существующие stage files. Polars сохраняется в обычной сортировке и wide staging. Дополнительный сравнительный замер без правок выявил, что Polars batch staging оставляет более высокий native watermark; использование уже существующего editable ingestion без правок уменьшает его без нового parser/backend. Затем write_distinct_result разделяет равные точные значения по `coalesce(hash(value),0)%8` и выполняет GROUP BY отдельно для каждой части. Коллизии hash не сливают значения, GROUP BY сравнивает сами строки. Все NULL принадлежат одной части, пустая строка остаётся отдельной. Singletons HAVING count=1 применяется после полного подсчёта значения в его единственной части.

Каждая group и final sort используют собственное соединение с 128 МиБ/2 threads; ingestion сохраняет прежний бюджет 512 МиБ. Между частями соединение закрывается, отмена проверяется и native interrupt остаётся рабочим. Частоты после объединения сортируются Value NULLS LAST в один Parquet и публикуются через cancel.publish; до публикации прежний output сохраняется. Частичные outputs/staging принадлежат TemporaryDirectory и удаляются после закрытия соединений, включая удержанный traceback.

Facet page использует физический порядок готового sorted Parquet, как существующий DiskResult.page. Projection, literal filter, LIMIT/OFFSET при preserve_insertion_order=True сохраняют этот порядок; отдельная ORDER BY не нужна и не должна заново сортировать миллионы значений. Многоряд-групповые и search регрессии подтверждают порядок и NULL last.

## Risks / Trade-offs

Восемь проходов narrow Parquet и staging могут увеличить время и временный диск. Один гигантский строковый ключ, другие источники allocations и произвольная кардинальность не получают безусловного предела RSS. Это измеренное снижение пика, не новый общий process memory limit. На схеме с малым числом вариантов стоимость дополнительных проходов измеряется отдельно.

## Validation

Точные counts по нескольким input parts; Unicode без нормализации, NULL/empty, имена со спецсимволами, zero rows/singletons; исходные AND/OR/правки/удаления/добавления в narrow/plain/wide. Ошибки и отмена ingestion/first-last-group/final-sort сохраняют прежний output и очищают scratch. Замеры 5/20 млн включают first/next/last page, буквальный/Unicode search, full result verification и активную native отмену каждой фазы. Полный pytest и CI четырёх платформ после измерений.
