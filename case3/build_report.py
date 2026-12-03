"""Build the Russian report from aggregate JSON files. Requires reportlab.

No source records or incident messages are embedded in the report.
"""
from __future__ import annotations
import csv
import html
import json
from pathlib import Path
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.styles import getSampleStyleSheet,ParagraphStyle
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import SimpleDocTemplate,Paragraph,Spacer,Table,TableStyle,PageBreak,Flowable,KeepTogether

BASE=Path(__file__).resolve().parent
M=json.loads((BASE/'metrics.json').read_text(encoding='utf-8'))
L=json.loads((BASE/'log_metrics.json').read_text(encoding='utf-8'))
V=json.loads((BASE/'validation.json').read_text(encoding='utf-8'))
assert V['all_assertions_passed'] and V['log_aggregate_invariants_checked']

def n(x):return f'{x:,}'.replace(',',' ')
def dec(x,d=1):return f'{x:.{d}f}'.replace('.',',')
def pct(a,b,d=1):return dec(100*a/b,d)+'%'
def h(x):return html.escape(str(x))
def ev(name):return next(r for r in L['events'] if r['Event']==name)
def csv_out(name,rows):
    with (BASE/name).open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)

b=M['buyer_paths'];p=M['payments'];tc=M['trial_conversion'];dv=M['shared_trial_devices'];q=M['quality']
clean_total=sum(b['sensitivity_cohort_counts'].values());clean_direct=b['sensitivity_cohort_counts']['no_recorded_trial_before']
direct=b['counts']['no_recorded_trial_before'];mature=tc['mature30_same_cohort_windows'];eligible=mature[0]['EligibleAccounts'];converted=mature[-1]['ConvertedAccounts']
spike=tc['mature30_lag_bins']['3-<4'];rec=next(r for r in M['payment_recovery']['mature7_first_order_groups'] if r['FirstOrderFinalStatus']=='failed')
ws=ev('WS_connect_failed');dns=ev('WS_failure_DNS_lookup');abnormal=L['abnormal_scheduled_delays_over_300seconds'];abn_count=sum(r['UniqueEvents'] for r in abnormal)
uuid=next(r for r in dv['by_identifier_format'] if r['IdentifierFormat']=='UUID36')
other=next(r for r in dv['by_identifier_format'] if r['IdentifierFormat']=='other')

HYPOTHESES=[
 {'ID':'H1','Hypothesis':'Покупка без зафиксированного триала — существенный сценарий.','Verdict':'Подтверждена в пределах выгрузки','Evidence':f'{n(clean_direct)} из {n(clean_total)} покупателей в проверочной группе ({pct(clean_direct,clean_total)}); во всей истории — {n(direct)} из {n(p["unique_full_buyers"])}.','Source':'orders + transactions + users','Limitation':'Отсутствие записи не доказывает отсутствие триала вне выгрузки.'},
 {'ID':'H2','Hypothesis':'Переход из триала в полный тариф сосредоточен около окончания трёх суток.','Verdict':'Подтверждена','Evidence':f'{n(converted)}/{n(eligible)} оплатили за 30 дней; {n(spike)}/{n(converted)} переходов произошли между 72 и 96 часами.','Source':'orders + transactions; product_trial','Limitation':'Не доказано, что оплату инициировал пользователь; эффект напоминаний не измерялся.'},
 {'ID':'H3','Hypothesis':'Неудачная первая попытка оплаты не означает окончательного отказа от покупки.','Verdict':'Подтверждена','Evidence':f'{n(rec["FullBuyers7Days"])} из {n(rec["EligibleAccounts"])} аккаунтов ({pct(rec["FullBuyers7Days"],rec["EligibleAccounts"])}) впервые оплатили полный тариф в следующие 7 дней.','Source':'orders + transactions','Limitation':'Время failed приближено через updated_at; причина отказа и эффект интерфейса не установлены.'},
 {'ID':'H4','Hypothesis':'Общие идентификаторы устройств позволяют искать повторные триалы разных аккаунтов.','Verdict':'Совпадения найдены; злоупотребление не доказано','Evidence':f'{n(uuid["SharedTrialIdentifiers"])} общих UUID связаны с {n(uuid["TrialAccountsInSharedIdentifiers"])} триальными аккаунтами. Один идентификатор другого формата связан с {n(other["LargestAllAccountGroup"])} аккаунтом.','Source':'devices + orders + transactions','Limitation':'Идентификаторы не уникальны для человека или физического устройства. Автоматическая блокировка по совпадению необоснованна.'},
 {'ID':'H5','Hypothesis':'Ошибки DNS и серии переподключений — повторяющийся сценарий в инцидентах.','Verdict':'Подтверждена для выборки инцидентов','Evidence':f'{n(dns["UniqueEvents"])} из {n(ws["UniqueEvents"])} ошибок WS — DNS ({pct(dns["UniqueEvents"],ws["UniqueEvents"])}); серии >=3 ошибок за 60 с найдены у {n(L["at_least_3_ws_failures_within_60seconds_accounts"])} аккаунтов.','Source':'logs.zip, application *.log','Limitation':'Выборка обращений не даёт частоту ошибок среди всех активных пользователей и не доказывает причину действиями пользователя.'},
 {'ID':'H6','Hypothesis':'В планировании переподключений встречаются аномально большие задержки.','Verdict':'Подтверждены сообщения планировщика','Evidence':f'{n(abn_count)} уникальных сообщений у {n(L["accounts_with_abnormal_scheduled_delays"])} аккаунтов с задержкой более 300 с; значения: '+', '.join(n(r['DelaySeconds'])+' с' for r in abnormal)+'.','Source':'logs.zip, WebSocketService scheduling reconnect','Limitation':'Нужна проверка кода таймера: сообщение лога не доказывает фактическое ожидание указанного времени.'},
 {'ID':'H7','Hypothesis':'Лимиты 500 МБ в день и 15 ГБ в месяц можно оптимизировать по текущей выгрузке.','Verdict':'Проверить нельзя','Evidence':'В выгрузке подключений и просмотров рекламы нет счётчиков переданных байтов и событий исчерпания лимита.','Source':'user_connection_logs_*; adv_view_history; db_structure','Limitation':'Число соединений, рекламных просмотров и строк access-лога не равно объёму трафика.'}
]
csv_out('hypotheses.csv',HYPOTHESES)
csv_out('trial_lag_distribution.csv',[{'LagDays':k,'ConvertedAccounts':tc['mature30_lag_bins'].get(k,0),'ShareOf30DayConverters':tc['mature30_lag_bins'].get(k,0)/converted} for k in ['0-<1','1-<3','3-<4','4-<7','7-30']])
csv_out('reconnect_anomalies.csv',abnormal)

pages=[]
def page(title,subtitle=''):
    x={'title':title,'subtitle':subtitle,'blocks':[]};pages.append(x);return x['blocks']
def P(blocks,text):blocks.append(('p',text))
def S(blocks,title):blocks.append(('s',title))
def T(blocks,headers,rows,widths=None):blocks.append(('table',(headers,rows,widths)))
def C(blocks,text):blocks.append(('callout',text))

x=page('Кейс 3. Продуктовые гипотезы','Анализ данных сервиса подписок · результат практики')
P(x,'Цель — сформулировать продуктовые гипотезы и проверить их на данных владельца сервиса: серверной базе и клиентских логах инцидентов. Выводы ниже относятся к предоставленной выгрузке, а предложения по изменению продукта требуют отдельной проверки.')
T(x,['Гипотеза','Результат'],[
 ['H1. Покупки без записи о триале',f'{pct(clean_direct,clean_total)} в группе с согласованными датами'],
 ['H2. Переход после триала',f'{pct(converted,eligible)} за 30 дней; пик на 3–4-е сутки'],
 ['H3. Покупка после failed',f'{pct(rec["FullBuyers7Days"],rec["EligibleAccounts"])} впервые оплатили за 7 дней'],
 ['H4. Повторные триалы',f'Совпадения ID найдены; злоупотребление не доказано'],
 ['H5. Сетевые инциденты',f'DNS: {pct(dns["UniqueEvents"],ws["UniqueEvents"])} ошибок соединения WS'],
 ['H6. Таймер переподключения',f'{n(abn_count)} сообщений с аномальным интервалом'],
 ['H7. Оптимальный лимит трафика','Данных об объёме трафика недостаточно']], [.48,.52])
S(x,'Что проанализировано')
P(x,f'В базе: {n(M["sources"]["users_rows"])} аккаунтов, {n(M["sources"]["orders_rows"])} заказов, {n(M["sources"]["transactions_rows"])} транзакций и {n(dv["devices_rows"])} записей устройств. Подтверждено {n(p["confirmed_orders"])} денежных оплат: {n(p["confirmed_trial_orders"])} триальных и {n(p["confirmed_full_orders"])} полных.')
P(x,f'Логи: все {n(L["scope"]["nested_archives"])} вложенных архивов для {n(L["archive_accounts"])} аккаунтов; {n(L["scope"]["application_files"])} файлов приложения, около {dec(L["scope"]["application_uncompressed_bytes"]/1e9)} ГБ текста. Все папки инцидентов сопоставлены с существующими аккаунтами. Повторяющиеся файлы и строки исключены из событийных подсчётов.')
C(x,'Основной результат: подтверждены сценарии H1–H3 и повторяемые наблюдения H5–H6. Для H4 подтверждены только совпадения идентификаторов. Оптимальные лимиты трафика по этим данным определить нельзя.')

x=page('H1. Покупки без зафиксированного триала','Подтверждена в пределах доступной истории')
S(x,'Гипотеза и проверка')
P(x,'Покупка полного тарифа без предшествующего зафиксированного триала — существенный сценарий. Для каждого аккаунта найдена первая подтверждённая покупка полного тарифа; перед ней проверены успешные триальные заказы и users.trial_used_at.')
T(x,['Группа покупателей','Всего','Без раннего триала','Доля'],[
 ['Все покупатели',n(p['unique_full_buyers']),n(direct),pct(direct,p['unique_full_buyers'])],
 ['Проверочная группа',n(clean_total),n(clean_direct),pct(clean_direct,clean_total)]],[.40,.17,.25,.18])
P(x,'Проверочная группа: регистрация не раньше 01.06.2025 и не позже первой полной оплаты. Такой отбор снижает влияние несогласованных дат и самой ранней части истории. Это проверка устойчивости вывода; группа не является случайной выборкой.')
S(x,'Сколько проходит до покупки')
P(x,f'Среди {n(b["registration_to_purchase_days"]["no_recorded_trial_before"]["n"])} покупателей без записи о раннем триале с неотрицательным интервалом медиана от регистрации до первой полной оплаты — {dec(b["registration_to_purchase_days"]["no_recorded_trial_before"]["median"])} дня. Для {n(b["registration_to_purchase_days"]["paid_trial_before"]["n"])} покупателей с ранней триальной оплатой — {dec(b["registration_to_purchase_days"]["paid_trial_before"]["median"])} дня.')
C(x,f'У {n(b["negative_registration_intervals"])} из {n(p["unique_full_buyers"])} покупателей ({pct(b["negative_registration_intervals"],p["unique_full_buyers"])}) первая оплата раньше users.created_at. Причина по выгрузке не установлена. Эти интервалы исключены из медиан. Время от регистрации также не равно времени активного использования бесплатного тарифа.')
S(x,'Вывод для продукта')
P(x,'Есть основание сохранить понятный прямой выбор платного тарифа для тех, кому триал не нужен. Гипотезу об улучшении конверсии таким экраном следует проверять A/B-тестом; текущие данные подтверждают наличие сценария, а не эффект изменения интерфейса.')
P(x,'Проверяемые источники: orders.user_id, trial, status, amount, updated_at; transactions.order_id, status; users.created_at, trial_used_at. Ограничение: отсутствие записи не доказывает отсутствие триала до или вне выгрузки.')

x=page('H2. Переход около конца трёхдневного триала','Подтверждена временная концентрация оплат')
P(x,'Гипотеза: большинство ранних переходов из триала в полный тариф приходится на окончание трёх суток. Проверка использует первый успешный триальный заказ и первую последующую денежную оплату полного тарифа.')
P(x,f'Выбраны {n(eligible)} аккаунтов, для каждого из которых после начала триала доступно не меньше 30 дней. {n(tc["prior_full_buyers_excluded"])} аккаунтов с полной оплатой ещё до первого триала исключены до формирования зрелой группы. Для всех окон ниже используется одна и та же группа.')
T(x,['Окно после триала','Оплатили','Из аккаунтов','Конверсия'],[[str(r['WindowDays'])+' дней',n(r['ConvertedAccounts']),n(r['EligibleAccounts']),pct(r['ConvertedAccounts'],r['EligibleAccounts'])] for r in mature],[.31,.23,.23,.23])
x.append(('chart',None))
P(x,f'Из {n(converted)} переходов за 30 дней {n(spike)} ({pct(spike,converted)}) произошли через 72–96 часов. Это {pct(spike,eligible)} всей зрелой группы. Медиана времени до полной оплаты среди перешедших — {dec(tc["mature30_conversion_lag_days"]["median"]*24,3)} часа. В product_trial текущая длительность Lite указана как 72 часа.')
C(x,'Данные подтверждают момент оплаты, но не её инициатора. Пик совместим с логикой продления или автосписания; он не доказывает, что пользователь вручную принял решение именно на третьи сутки. Поле orders.pre_payment равно f у всех первых полных оплат этой группы; его бизнес-смысл в материалах не описан.')
P(x,'Для продукта: проверить понятность даты и суммы следующего списания, управление продлением и напоминание перед концом триала. Эффект оценивать по оплатам, отменам, возвратам и обращениям, а не по одной конверсии. Источники расчёта: orders + transactions; таблицы trial_same_cohort.csv, trial_lag_distribution.csv.')

x=page('H3. Возврат к оплате после неудачи','Подтверждена последующая первая покупка')
P(x,'Гипотеза: неудачная первая попытка оплаты полного тарифа не означает окончательный отказ от покупки. Найден первый по created_at заказ полного тарифа с положительной суммой. Анализируется группа, где его итоговый статус — failed.')
T(x,['Показатель','Значение'],[
 ['Аккаунты без более ранней полной оплаты и с 7 днями наблюдения',n(rec['EligibleAccounts'])],
 ['Впервые оплатили полный тариф в следующие 7 дней',n(rec['FullBuyers7Days'])],
 ['Доля последующих покупателей',pct(rec['FullBuyers7Days'],rec['EligibleAccounts'])],
 ['Медиана до успешной оплаты среди вернувшихся',dec(M['payment_recovery']['recovery_lag_days']['median']*24)+' часа'],
 ['Исключены: оплатили до времени итогового failed',n(M['payment_recovery']['failed_accounts_already_paid_before_failure_time_excluded'])]],[.75,.25])
S(x,'Как обеспечен порядок событий')
P(x,'Начало отсчёта — updated_at первого неудачного заказа: это приближение времени фиксации итогового failed. Включаются только аккаунты с полным семидневным окном после этого момента. Успех требует нового подтверждённого полного платежа не раньше начала отсчёта и не позже семи дней; аккаунты, уже купившие полный тариф раньше этого момента, исключены.')
C(x,'Статус заказа взят из итогового состояния базы; журнал смены статусов отсутствует. Поэтому время failed приближённое. Найденная доля описывает последующие покупки, но не доказывает, что сообщение об ошибке, повторная кнопка или смена способа оплаты вызвали эти покупки.')
S(x,'Вывод для продукта')
P(x,'Есть основание проверить сценарий восстановления оплаты: ясная причина ошибки, проверка текущего статуса и удобный повтор. Успех изменения следует измерять долей первых полных оплат за 7 дней после отказа при контроле повторных списаний и обращений. Платёжные провайдеры по этим данным не сравниваются: их аудитории и периоды могут различаться.')
P(x,'Проверяемые источники: orders.created_at, updated_at, trial, amount, status; transactions.order_id, status. Подробные агрегаты: payment_recovery.csv и metrics.json.')

x=page('H4. Повторные триалы и качество устройств','Совпадения подтверждены; намеренное злоупотребление не установлено')
P(x,'Гипотеза: часть людей создаёт новые аккаунты ради повторного триала. Косвенный признак — разные аккаунты с подтверждённой триальной оплатой, связанные с одинаковым devices.device_identifier. Сначала проверена пригодность самого признака.')
T(x,['Формат идентификатора','Общих значений','Триальных аккаунтов','Макс. триалов в группе'],[
 ['UUID из 36 символов',n(uuid['SharedTrialIdentifiers']),n(uuid['TrialAccountsInSharedIdentifiers']),n(uuid['LargestTrialGroup'])],
 ['Другие значения',n(other['SharedTrialIdentifiers']),n(other['TrialAccountsInSharedIdentifiers']),n(other['LargestTrialGroup'])]],[.37,.19,.23,.21])
P(x,f'Непустой идентификатор есть лишь в {n(dv["nonempty_device_identifier_rows"])} из {n(dv["devices_rows"])} строк устройств ({pct(dv["nonempty_device_identifier_rows"],dv["devices_rows"])}). Исключены известные заглушки. Даже после этого один идентификатор другого формата связан с {n(other["LargestAllAccountGroup"])} аккаунтом во всей таблице, а один UUID — с {n(uuid["LargestAllAccountGroup"])}. Формат UUID сам по себе не гарантирует уникальность.')
P(x,f'В платёжной истории {n(p["unique_trial_accounts"])} аккаунта с триальной оплатой. У пяти аккаунтов по два подтверждённых триальных заказа, у остальных — по одному. Это подтверждает повторные триальные платежи на уровне аккаунта, но причина повторов по данным не установлена.')
C(x,'Связь по идентификатору не доказывает одного человека или одно физическое устройство. У devices нет created_at, поэтому нельзя установить, что привязка устройства существовала именно в момент триала. Аккаунт может иметь несколько устройств и входить в несколько групп; строки таблицы нельзя складывать как независимые аудитории.')
S(x,'Что можно сделать')
P(x,'Использовать совпадения как список кандидатов для внутренней проверки. Для надёжного ограничения нужны документированная семантика ID, история привязок, подтверждённый ключ установки и независимые допустимые признаки. Клиентские логи инцидентов — выборка обращений, поэтому они не дают основания оценивать массовость обхода триала.')
P(x,'Проверяемые источники: devices.user_id, device_identifier; orders.user_id, trial; transactions.status. Агрегаты: device_identifier_quality.csv. Вывод: автоматическая блокировка по одному совпадению необоснованна.')

x=page('H5. Сетевые ошибки в инцидентах','Подтверждён повторяющийся сценарий ошибок и повторов')
P(x,'Гипотеза: в инцидентах часто повторяются проблемы разрешения адреса сервера и последовательности неудачных переподключений. Для проверки обработаны все вложенные архивы, только файлы приложения *.log; сетевые access-логи не используются как признак ошибки пользователя.')
rows=[]
for key,label in [('WS_failure_DNS_lookup','Не удалось разрешить имя (DNS)'),('WS_failure_timeout','Тайм-аут'),('WS_failure_HTTP_401','HTTP 401'),('WS_failure_TLS_handshake','TLS handshake')]:
    r=ev(key);rows.append([label,n(r['UniqueEvents']),pct(r['UniqueEvents'],ws['UniqueEvents']),n(r['IncidentAccounts'])])
remaining=ws['UniqueEvents']-sum(ev(k)['UniqueEvents'] for k in ['WS_failure_DNS_lookup','WS_failure_timeout','WS_failure_HTTP_401','WS_failure_TLS_handshake'])
rows.append(['Остальные',n(remaining),pct(remaining,ws['UniqueEvents']),'—'])
T(x,['Ошибка соединения WS','Событий','Доля','Аккаунтов'],rows,[.48,.20,.16,.16])
P(x,f'Всего {n(ws["UniqueEvents"])} уникальных сообщений WebSocketService «connect failed» у {n(ws["IncidentAccounts"])} аккаунтов. DNS-события встречаются у {n(dns["IncidentAccounts"])} аккаунтов. Не менее трёх неудач за 60 секунд без наблюдаемого успешного подключения между ними найдены у {n(L["at_least_3_ws_failures_within_60seconds_accounts"])} аккаунтов.')
P(x,f'В {n(L["failure_followed_by_connection_within_5minutes"])} последовательностях после последней неудачи наблюдается успешное соединение в течение пяти минут; такие последовательности есть у {n(L["accounts_with_such_recovery"])} аккаунтов. Это события одного аккаунта в клиентском времени; непрерывность сессии и конкретное действие пользователя не гарантированы.')
C(x,'Выборка содержит инциденты {n} аккаунтов, а не всех активных клиентов. Доля DNS рассчитана среди сообщений об ошибках WS, а не среди пользователей или всех соединений. По ней нельзя вычислить общую доступность сервиса.'.format(n=n(L['archive_accounts'])))
S(x,'Вывод для продукта')
P(x,'Есть основание отдельно обрабатывать DNS, тайм-аут и авторизацию: показывать понятный статус и предлагать подходящий путь восстановления. В логах уже есть интервалы повторов 1, 4, 8, 16 и 30 секунд; отсутствие backoff не утверждается. Эффект изменений следует проверить по успешному восстановлению и времени до него.')
P(x,'Подсчёт: дедупликация по аккаунту и SHA-256 файла, затем по точной строке события со временем. Обёртка WebSocketClient не считается второй ошибкой той же попытки. Источники: incident_events.csv, log_metrics.json; алгоритм analyze_logs.py.')

x=page('H6. Аномальные интервалы переподключения','Подтверждены некорректно выглядящие значения в сообщениях планировщика')
P(x,'Гипотеза: отдельные проблемы восстановления связи могут быть связаны с аномальными значениями задержки планировщика. В сообщениях WebSocketService «scheduling reconnect in …s (attempt …)» извлечены интервал и номер попытки. Для выделения явно ненормальных значений использован порог больше 300 секунд.')
T(x,['Задержка, секунд','Попытка','Уникальных сообщений'],[[n(r['DelaySeconds']),str(r['Attempt']),n(r['UniqueEvents'])] for r in abnormal],[.50,.20,.30])
P(x,f'Найдено {n(abn_count)} уникальных сообщений у {n(L["accounts_with_abnormal_scheduled_delays"])} аккаунтов. Для сравнения: остальные встречающиеся задержки — '+', '.join(str(d)+' с' for d in sorted(int(d) for d in L['reconnect_delay_seconds_counts'] if int(d)<=300))+'. Аномальные интервалы на много порядков превышают разумное время интерактивного восстановления.')
P(x,'Версии, зафиксированные в соответствующих файлах логов: '+', '.join(version for version in sorted(L['abnormal_delay_app_versions']) if version!='not_recorded_in_file')+'. Для '+str(L['abnormal_delay_app_versions'].get('not_recorded_in_file',0))+' сообщений версия в файле не зафиксирована. Разбивка чисел сохранена в log_metrics.json.')
S(x,'Что подтверждено и что ещё проверить')
P(x,'Подтверждён факт записи этих значений планировщиком. Нельзя заключить, что таймер действительно ждал указанное время, что пользователь потерял доступ именно из-за него или что причина — конкретное переполнение: исходный код приложения и трассировка исполнения не предоставлены.')
C(x,'Рекомендация: проверить расчёт задержки на больших номерах попыток и ограничение максимального интервала, сопоставить логируемое значение с фактически установленным таймером. При воспроизведении контролировать восстановление после DNS-ошибки и смены сети. Перечисленные версии — место наблюдения, а не сравнение надёжности версий.')
P(x,'Проверяемые источники: logs.zip → application *.log → тег WebSocketService, шаблон scheduling reconnect. Таблица reconnect_anomalies.csv содержит только числа; индивидуальные идентификаторы и сообщения из логов не опубликованы.')

x=page('H7. Лимиты трафика и границы анализа','Оптимальный объём по предоставленным данным определить нельзя')
P(x,'Гипотеза: лимиты бесплатного тарифа 500 МБ в день и 15 ГБ в месяц можно скорректировать по реальному потреблению. Проверены поля журналов соединений и просмотров рекламы, структура базы и доступные виды клиентских логов.')
T(x,['Источник','Что есть','Чего не хватает'],[
 ['user_connection_logs_*','Аккаунт, узел, подписка, дата соединения','Байты приёма/отдачи, начало и конец измерения'],
 ['adv_view_history','Аккаунт и дата просмотра','Причина просмотра, фактическое начисление и расход'],
 ['Клиентские логи','Соединения и диагностические сообщения','Согласованный счётчик расхода бесплатного тарифа']],[.29,.34,.37])
P(x,'Число соединений и просмотров рекламы не является объёмом трафика. Даже счётчик фактически переданных байтов без событий упора в лимит не покажет неудовлетворённый спрос: действующий лимит ограничивает наблюдаемое потребление.')
P(x,'Для проверки нужны: обезличенный ключ аккаунта и тарифа, суточные и месячные байты, часовой пояс расчёта, момент достижения лимита, попытки продолжить работу, размер рекламной прибавки. Затем можно оценить распределения и проверить несколько лимитов экспериментом с метриками удержания, рекламных просмотров и платных переходов.')
S(x,'Правила расчёта и качества')
P(x,'Оплата = orders.status=paid, amount>0 и хотя бы одна transactions.status=completed. Исключены 255 нулевых paid-заказов и один положительный paid-заказ без completed-транзакции. Денежные суммы разных валют не складывались.')
P(x,f'Граница наблюдения оплат — {M["sources"]["cutoff"][:19].replace("T"," ")} по максимальному orders.updated_at. Это конец доступной истории, не гарантия полноты вне выгрузки. Время оплаты приближено orders.updated_at: у {n(p["confirmed_orders"])} подтверждённых заказов медианное отличие от transactions.updated_at — {dec(q["order_vs_completed_transaction_updated_seconds"]["median"],4)} с; максимум — {dec(q["order_vs_completed_transaction_updated_seconds"]["max"],3)} с.')
P(x,f'Серверные даты без зоны трактуются как UTC; trial_used_at с +03:00 приведён к UTC. У {n(tc["trial_markers_matching_first_order_within_one_second"])} пар маркер и первая триальная оплата совпали с точностью лучше секунды. У {n(tc["marker_vs_first_trial_time_days"]["n"]-tc["trial_markers_matching_first_order_within_one_second"])} пар расхождение больше, максимум — {dec(tc["marker_vs_first_trial_time_days"]["max"])} дня; у одного аккаунта маркер отсутствует. Клиентские часы не объединялись с серверными для расчёта интервалов.')
P(x,'Платёжные результаты независимо пересчитаны через pandas: размеры групп, сценарии без триала, зрелая конверсия и последующая оплата после failed совпали. В validation.json записан результат проверки. В опубликованных материалах — код и агрегаты; исходные аккаунты, секреты и индивидуальные логи не включены.')

# Markdown and PDF share the same content blocks.
md=['# Кейс 3. Гипотезы и подтверждение на данных','']
for i,pg in enumerate(pages):
    md.extend(['## '+pg['title'],'',pg['subtitle'],''])
    for kind,value in pg['blocks']:
        if kind in {'p','callout'}:md.extend([('> ' if kind=='callout' else '')+value,''])
        elif kind=='s':md.extend(['### '+value,''])
        elif kind=='table':
            headers,rows,_=value
            md.append('| '+' | '.join(headers)+' |');md.append('| '+' | '.join('---' for _ in headers)+' |')
            md.extend('| '+' | '.join(str(c).replace('|','/') for c in r)+' |' for r in rows);md.append('')
        elif kind=='chart':md.extend(['![Конверсия одной зрелой группы](trial_conversion.svg)',''])
(BASE/'report.md').write_text('\n'.join(md),encoding='utf-8')

# Simple exportable vector chart.
svg=['<svg xmlns="http://www.w3.org/2000/svg" width="900" height="285" viewBox="0 0 900 285">','<rect width="900" height="285" fill="#ffffff"/>','<g font-family="Arial,sans-serif" fill="#213547">','<text x="24" y="32" font-size="21" font-weight="bold">Переход в полный тариф: одна группа из '+n(eligible)+' аккаунтов</text>']
for i,row in enumerate(mature):
    yy=65+i*65;frac=row['Conversion']
    svg.extend([f'<text x="24" y="{yy+24}" font-size="19">{row["WindowDays"]} дней</text>',f'<rect x="135" y="{yy}" width="610" height="34" rx="4" fill="#e9eef2"/>',f'<rect x="135" y="{yy}" width="{610*frac:.2f}" height="34" rx="4" fill="#277d9b"/>',f'<text x="765" y="{yy+24}" font-size="20">{pct(row["ConvertedAccounts"],eligible)}</text>'])
svg.extend(['<text x="24" y="272" font-size="15">Доля аккаунтов с подтверждённой полной оплатой; всем доступно 30 дней наблюдения.</text>','</g></svg>'])
(BASE/'trial_conversion.svg').write_text('\n'.join(svg),encoding='utf-8')

pdfmetrics.registerFont(TTFont('Arial','C:/Windows/Fonts/arial.ttf'))
pdfmetrics.registerFont(TTFont('Arial-Bold','C:/Windows/Fonts/arialbd.ttf'))
styles=getSampleStyleSheet()
styles.add(ParagraphStyle(name='BodyRU',fontName='Arial',fontSize=9.6,leading=13.6,spaceAfter=8,textColor=colors.HexColor('#243746')))
styles.add(ParagraphStyle(name='TitleRU',fontName='Arial-Bold',fontSize=19,leading=23,spaceAfter=7,textColor=colors.HexColor('#19394a')))
styles.add(ParagraphStyle(name='SubRU',fontName='Arial',fontSize=10.4,leading=14,spaceAfter=15,textColor=colors.HexColor('#577080')))
styles.add(ParagraphStyle(name='SectionRU',fontName='Arial-Bold',fontSize=11.2,leading=15,spaceBefore=6,spaceAfter=7,textColor=colors.HexColor('#19394a')))
styles.add(ParagraphStyle(name='CellRU',fontName='Arial',fontSize=8.6,leading=11.6,textColor=colors.HexColor('#243746')))
styles.add(ParagraphStyle(name='CellHeadRU',fontName='Arial-Bold',fontSize=8.6,leading=11.6,textColor=colors.white))
W=A4[0]-36*mm
class Bars(Flowable):
    def __init__(self):Flowable.__init__(self);self.width=W;self.height=100
    def draw(self):
        c=self.canv
        for i,row in enumerate(mature):
            y=76-i*29;c.setFont('Arial',9);c.setFillColor(colors.HexColor('#243746'));c.drawString(0,y+5,str(row['WindowDays'])+' дней')
            c.setFillColor(colors.HexColor('#e9eef2'));c.roundRect(52,y,W-110,18,3,fill=1,stroke=0)
            c.setFillColor(colors.HexColor('#277d9b'));c.roundRect(52,y,(W-110)*row['Conversion'],18,3,fill=1,stroke=0)
            c.setFillColor(colors.HexColor('#243746'));c.drawRightString(W,y+5,pct(row['ConvertedAccounts'],eligible))
def para(text,style='BodyRU'):return Paragraph(h(text),styles[style])
story=[]
for i,pg in enumerate(pages):
    if i:story.append(PageBreak())
    story.extend([para(pg['title'],'TitleRU'),para(pg['subtitle'],'SubRU')])
    for kind,value in pg['blocks']:
        if kind=='p':story.append(para(value))
        elif kind=='s':story.append(para(value,'SectionRU'))
        elif kind=='chart':story.extend([Bars(),Spacer(1,5)])
        elif kind=='callout':
            tab=Table([[para(value)]],colWidths=[W]);tab.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,-1),colors.HexColor('#edf4f7')),('BOX',(0,0),(-1,-1),.5,colors.HexColor('#b8d2df')),('LEFTPADDING',(0,0),(-1,-1),10),('RIGHTPADDING',(0,0),(-1,-1),10),('TOPPADDING',(0,0),(-1,-1),8),('BOTTOMPADDING',(0,0),(-1,-1),4)]));story.extend([tab,Spacer(1,9)])
        elif kind=='table':
            headers,rows,widths=value
            widths=widths or [1/len(headers)]*len(headers)
            data=[[para(t,'CellHeadRU') for t in headers]]+[[para(t,'CellRU') for t in row] for row in rows]
            tab=Table(data,colWidths=[W*x for x in widths],repeatRows=1,hAlign='LEFT');tab.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#27566b')),('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.HexColor('#f0f5f7'),colors.white]),('VALIGN',(0,0),(-1,-1),'TOP'),('LEFTPADDING',(0,0),(-1,-1),7),('RIGHTPADDING',(0,0),(-1,-1),7),('TOPPADDING',(0,0),(-1,-1),7),('BOTTOMPADDING',(0,0),(-1,-1),7),('LINEBELOW',(0,0),(-1,0),.5,colors.HexColor('#27566b'))]));story.extend([tab,Spacer(1,10)])
pdfdir=BASE.parent/'pdf';pdfdir.mkdir(exist_ok=True)
def footer(canvas,doc):
    canvas.saveState();canvas.setStrokeColor(colors.HexColor('#cedae0'));canvas.line(18*mm,16*mm,A4[0]-18*mm,16*mm)
    canvas.setFont('Arial',8);canvas.setFillColor(colors.HexColor('#607786'));canvas.drawString(18*mm,11*mm,'Практика · Кейс 3 · данные владельца сервиса');canvas.drawRightString(A4[0]-18*mm,11*mm,str(doc.page));canvas.restoreState()
doc=SimpleDocTemplate(str(pdfdir/'case3_report.pdf'),pagesize=A4,rightMargin=18*mm,leftMargin=18*mm,topMargin=17*mm,bottomMargin=22*mm,title='Кейс 3. Продуктовые гипотезы',author='')
doc.build(story,onFirstPage=footer,onLaterPages=footer)
(BASE/'README.md').write_text('''# Кейс 3. Продуктовые гипотезы

Решение на данных владельца сервиса: гипотезы, проверка, результат и ограничения.

- [Описание решения и результаты](report.md)
- [Отчёт PDF](../pdf/case3_report.pdf)
- [Таблица гипотез](hypotheses.csv)
- [Анализ базы](analyze_case3.py) и [анализ логов](analyze_logs.py)
- [Независимая сверка](verify_results.py) и [её результат](validation.json)

Сопроводительные CSV содержат агрегаты конверсии, оплат, качества идентификаторов и инцидентов. Полные численные результаты — в `metrics.json` и `log_metrics.json`. Скрипт `build_report.py` собирает отчёт из этих агрегатов.

Исходная база и индивидуальные логи не опубликованы. Совпадения устройств не доказывают злоупотребление, а оптимальные лимиты трафика без измерений расхода определить нельзя.
''',encoding='utf-8')
(BASE/'requirements.txt').write_text('pandas>=2.2,<4\nreportlab>=4.4,<5\n',encoding='utf-8')
print('Created report.md, hypotheses.csv, chart, README and PDF from verified aggregates.')

if __name__=='__main__':pass
