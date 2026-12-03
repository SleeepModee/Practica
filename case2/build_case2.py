"""Build the diagram and report after analysis: python build_case2.py"""
from __future__ import annotations

import json
import math
from html import escape
from pathlib import Path
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from reportlab.platypus import SimpleDocTemplate, Paragraph, Table, TableStyle, Spacer, PageBreak

ROOT = Path(__file__).resolve().parent
PDF = ROOT.parent / "pdf"
S = json.loads((ROOT / "summary.json").read_text(encoding="utf-8"))
NAMES = [a["ActivityName"] for a in S["activity_counts"]]
INDEX = {a: f"N{i}" for i, a in enumerate(NAMES)}


def fonts():
    base = Path("C:/Windows/Fonts")
    pdfmetrics.registerFont(TTFont("ArialCase2", str(base / "arial.ttf")))
    pdfmetrics.registerFont(TTFont("ArialCase2Bold", str(base / "arialbd.ttf")))
    pdfmetrics.registerFontFamily("ArialCase2", normal="ArialCase2", bold="ArialCase2Bold")


def scheme():
    width, height = 1400, 1080
    page = landscape(A4)
    c = canvas.Canvas(str(PDF / "case2_scheme.pdf"), pagesize=page)
    c.setTitle("Схема процесса по журналу кейса 2")
    scale = min((page[0]-28)/width, (page[1]-28)/height)
    c.translate((page[0]-width*scale)/2, (page[1]-height*scale)/2)
    c.scale(scale, scale)
    svg = [f'<svg xmlns="http://www.w3.org/2000/svg" width="1400" height="1080" viewBox="0 0 1400 1080"><title>Схема процесса по журналу кейса 2</title><rect width="1400" height="1080" fill="white"/>']
    def line(points, color="#3B5263", arrow=True):
        c.setStrokeColor(colors.HexColor(color)); c.setLineWidth(2.5)
        path = c.beginPath(); path.moveTo(points[0][0], height-points[0][1])
        for x,y in points[1:]: path.lineTo(x,height-y)
        c.drawPath(path)
        svg.append('<polyline points="'+" ".join(f"{x},{y}" for x,y in points)+f'" fill="none" stroke="{color}" stroke-width="2.5"/>')
        if arrow:
            a,b = points[-2],points[-1]; angle=math.atan2(b[1]-a[1],b[0]-a[0]); size=11
            pts=[b,(b[0]-size*math.cos(angle-.4),b[1]-size*math.sin(angle-.4)),(b[0]-size*math.cos(angle+.4),b[1]-size*math.sin(angle+.4))]
            c.setFillColor(colors.HexColor(color)); p=c.beginPath();p.moveTo(pts[0][0],height-pts[0][1])
            for x,y in pts[1:]:p.lineTo(x,height-y)
            p.close();c.drawPath(p,stroke=0,fill=1)
            svg.append('<polygon points="'+" ".join(f"{x:.2f},{y:.2f}" for x,y in pts)+f'" fill="{color}"/>')
    def text(x,y,value,size=18,bold=False,color="#173A56",anchor="middle"):
        font="ArialCase2Bold" if bold else "ArialCase2"
        c.setFillColor(colors.HexColor(color));c.setFont(font,size)
        {"middle":c.drawCentredString,"start":c.drawString,"end":c.drawRightString}[anchor](x,height-y,value)
        svg.append(f'<text x="{x}" y="{y}" font-family="Arial, sans-serif" font-size="{size}" font-weight="{700 if bold else 400}" fill="{color}" text-anchor="{anchor}">{escape(value)}</text>')
    def label(x,y,value,color="#3B5263"):
        tw=pdfmetrics.stringWidth(value,"ArialCase2",17)+12
        c.setFillColor(colors.white);c.rect(x-tw/2,height-y-5,tw,23,stroke=0,fill=1)
        svg.append(f'<rect x="{x-tw/2}" y="{y-18}" width="{tw}" height="23" fill="white"/>')
        text(x,y,value,17,color=color)
    def node(cx,cy,w,h,lines,role,count,kind="task"):
        fill,stroke={"task":("#F1F5F8","#44657D"),"start":("#E5EEF4","#234F6D"),"success":("#E7F2ED","#326B55"),"reject":("#F8EDEC","#8B4F4F"),"cancel":("#F8F1E5","#8B6B38")}[kind]
        radius=28 if kind!="task" else 9
        x,y=cx-w/2,cy-h/2
        c.setFillColor(colors.HexColor(fill));c.setStrokeColor(colors.HexColor(stroke));c.setLineWidth(2.5)
        c.roundRect(x,height-y-h,w,h,radius,fill=1,stroke=1)
        svg.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{radius}" fill="{fill}" stroke="{stroke}" stroke-width="2.5"/>')
        top=cy-((len(lines)-1)*21+34)/2
        for i,s in enumerate(lines):text(cx,top+i*21,s,18,True,color=stroke)
        text(cx,top+len(lines)*21,role,15,color="#536777")
        text(cx,top+len(lines)*21+20,str(count),17,True,color=stroke)

    text(700,26,"Процесс закупки по журналу событий",27,True)
    # Each arrow is one of the twelve observed activity pairs.
    edge_geometry = [
        ([(700,107),(700,169)],(760,145,"1 000")),
        ([(700,251),(700,322)],(790,289,"accept: 1 129")),
        ([(550,210),(420,210),(420,310),(335,310)],(460,195,"reject: 45")),
        ([(700,408),(700,489)],(790,453,"accept: 911")),
        ([(850,343),(905,343),(905,233),(955,233)],(1000,285,"return: 174")),
        ([(955,190),(850,190)],(903,170,"accept: 174")),
        ([(550,365),(335,365)],(440,348,"reject: 18")),
        ([(850,387),(955,387)],(903,368,"cancel: 26")),
        ([(700,571),(700,784)],(785,670,"без доп.: 702")),
        ([(850,530),(1100,530),(1100,640)],(1010,512,"с доп.: 209")),
        ([(1100,730),(1100,825),(850,825)],(1010,807,"accept: 209")),
        ([(700,866),(700,931)],(790,906,"accept: 911")),
    ]
    for i,(points,lab) in enumerate(edge_geometry):
        color="#79618F" if i in [4,5] else "#3B5263"
        line(points,color);label(*lab,color=color)
    node(700,70,300,74,["Регистрация заявки"],"system",1000,"start")
    node(700,210,300,82,["Первичная проверка"],"specialist",1174)
    node(700,365,300,86,["Согласование руководителем"],"manager",1129)
    node(700,530,300,82,["Проверка бюджета"],"finance",911)
    node(1100,685,290,96,["Дополнительное","согласование"],"director",209)
    node(700,825,300,82,["Исполнение закупки"],"procurement",911)
    node(700,970,300,78,["Заявка выполнена"],"system",911,"success")
    node(200,335,270,86,["Заявка отклонена"],"system",63,"reject")
    node(1100,365,290,86,["Заявка отменена"],"system",26,"cancel")
    node(1100,210,290,82,["Доработка заявки"],"requester",174)
    text(62,790,"Легенда",22,True,anchor="start")
    for i,s in enumerate(["Блок - действие и его фактическая роль.","Внизу блока - число событий.","Стрелка - следующее действие.","У стрелки - результат и число переходов.","Повторные выполнения учитываются.","Всего: 1 000 заявок и 6 508 событий."]):text(62,825+29*i,s,17,anchor="start",color="#536777")
    text(700,1054,"Наблюдаемые альтернативы. Исходные шлюзы и условия системы в журнале не заданы.",17,color="#536777")
    c.showPage();c.save();svg.append("</svg>")
    (ROOT/"process.svg").write_text("\n".join(svg),encoding="utf-8")

    mmd=["flowchart TD"]
    for a in S["activity_counts"]:
        name=a["ActivityName"];label_text=f"{name}<br/>{a['Roles']}; событий: {a['Events']}"
        shape=f'(["{label_text}"])' if name in ["Регистрация заявки","Заявка выполнена","Заявка отклонена","Заявка отменена"] else f'["{label_text}"]'
        mmd.append(f'  {INDEX[name]}{shape}')
    for e in S["transitions"]:
        source=e["SourceActivity"]; result=e["SourceResults"].split(":")[0]
        label_text=str(e["Occurrences"]) if result=="(empty)" else f'{result}: {e["Occurrences"]}'
        mmd.append(f'  {INDEX[source]} -->|"{label_text}"| {INDEX[e["TargetActivity"]]}')
    (ROOT/"process.mmd").write_text("\n".join(mmd)+"\n",encoding="utf-8")
    (ROOT/"scheme.md").write_text("# Схема процесса кейса 2\n\n![Схема процесса](process.svg)\n\n[Версия для печати в PDF](../pdf/case2_scheme.pdf). "
        "В блоках указано число событий, у стрелок - число непосредственно следующих переходов. "
        "Повторные выполнения одной заявки учитываются. Схема обобщает наблюдаемые маршруты; "
        "исходные шлюзы и точные условия переходов не переданы.\n\n## Схема в Mermaid\n\n```mermaid\n"+"\n".join(mmd)+"\n```\n",encoding="utf-8")


def report():
    styles={
        "title":ParagraphStyle("title",fontName="ArialCase2Bold",fontSize=21,leading=25,textColor=colors.HexColor("#173A56"),spaceAfter=12),
        "h1":ParagraphStyle("h1",fontName="ArialCase2Bold",fontSize=14,leading=18,textColor=colors.HexColor("#173A56"),spaceBefore=9,spaceAfter=8),
        "h2":ParagraphStyle("h2",fontName="ArialCase2Bold",fontSize=10.5,leading=14,spaceBefore=7,spaceAfter=5),
        "body":ParagraphStyle("body",fontName="ArialCase2",fontSize=10,leading=13.7,spaceAfter=8),
        "small":ParagraphStyle("small",fontName="ArialCase2",fontSize=8.8,leading=11.6,spaceAfter=5),
        "cell":ParagraphStyle("cell",fontName="ArialCase2",fontSize=8.8,leading=11.4),
        "head":ParagraphStyle("head",fontName="ArialCase2Bold",fontSize=8.8,leading=11.4,textColor=colors.white),
    }
    story=[];md=[]
    def p(value,style="body"):
        story.append(Paragraph(escape(value),styles[style]));md.append({"title":"# ","h1":"## ","h2":"### "}.get(style,"")+value+"\n")
    def table(headers,rows,widths):
        cells=[[Paragraph(escape(str(x)),styles["head"]) for x in headers]]+[[Paragraph(escape(str(x)),styles["cell"]) for x in r] for r in rows]
        t=Table(cells,colWidths=widths,repeatRows=1,hAlign="LEFT");t.setStyle(TableStyle([
            ("BACKGROUND",(0,0),(-1,0),colors.HexColor("#234F6D")),("VALIGN",(0,0),(-1,-1),"TOP"),
            ("LEFTPADDING",(0,0),(-1,-1),6),("RIGHTPADDING",(0,0),(-1,-1),6),
            ("TOPPADDING",(0,0),(-1,-1),6),("BOTTOMPADDING",(0,0),(-1,-1),6),
            ("ROWBACKGROUNDS",(0,1),(-1,-1),[colors.HexColor("#EFF4F7"),colors.white]),
            ("LINEBELOW",(0,1),(-1,-1),.3,colors.HexColor("#D7E0E6"))]));story.extend([t,Spacer(1,8)])
        md.extend(["| "+" | ".join(headers)+" |","| "+" | ".join("---" for _ in headers)+" |"]+["| "+" | ".join(map(str,r))+" |" for r in rows]+[""])
    def newpage():story.append(PageBreak());md.append("\n---\n")

    p("Восстановление процесса закупки","title")
    p("Кейс 2. Анализ журнала событий","small")
    p("1. Исходные данные и подготовка","h1")
    p(f"Исследован синтетический журнал students.csv: {S['events']:,} событий по {S['cases']:,} завершённым заявкам. ".replace(",", " ") +
      f"Зафиксированы 10 разных действий, 4 508 завершений человеческих заданий, 1 000 стартов и 1 000 завершений процессов. "
      "Наблюдаемые события относятся к периоду с 12 января по 8 июля 2026 года. Журнал использован целиком, без отсечения поздних завершений.")
    p("CSV прочитан как UTF-8 с BOM, с запятой в качестве разделителя. Строки объединены по ProcessInstanceId и внутри каждой заявки "
      "отсортированы по числовому EventIndex. Глобальный порядок строк не использовался как порядок одной истории. "
      "ActivityId рассматривался как непрозрачный идентификатор, а не указание позиции этапа.")
    p("Не обнаружены дубли событий и TaskId, пропуски или повторы индексов, обратный ход времени и изменение суммы/версии внутри заявки. "
      "Каждая история имеет один старт и одно окончание. Пустые UserId и TaskId у автоматических границ допустимы; повтор активности "
      "с новым TaskId сохранён как самостоятельное выполнение.")
    p("2. Действия и фактические исполнители","h1")
    table(["ActivityName","Событий","Заявок","Роль"],[[a['ActivityName'],a['Events'],a['NumberOfCases'],a['Roles']] for a in S['activity_counts']],[226,58,58,169])
    p("Событий может быть больше, чем заявок: первичная проверка и согласование повторяются после возвратов. Регистрация и первичная "
      "проверка есть во всех 1 000 историях. Руководитель участвует в 955 заявках; остальные 45 отклонены на первичной проверке.","small")

    newpage()
    p("3. Восстановленная схема","h1")
    p("Основной успешный маршрут: регистрация заявки > первичная проверка > согласование руководителем > проверка бюджета > "
      "исполнение закупки > заявка выполнена. Он встречается 567 раз, то есть в 56,7% всех историй.")
    p("Первичная проверка ведёт к руководителю при accept (1 129 переходов с учётом повторов) или к отказу при reject (45). "
      "У руководителя наблюдаются четыре результата: accept ведёт к бюджету (911), return - к доработке (174), reject - к отказу (18), "
      "cancel - к отмене (26). После доработки повторяются первичная проверка и решение руководителя.")
    p("Проверка бюджета присутствует во всех 911 успешных заявках. После неё 702 заявки переходят прямо к исполнению, "
      "209 - через дополнительное согласование директором. Дополнительное согласование не обязательно для всех успешных заявок: "
      "его доля среди них 22,9%, среди всего журнала - 20,9%. Исполнение закупки также наблюдается во всех 911 успешных заявках.")
    p("Окончания различаются по смыслу: «Заявка выполнена» - 911 (91,1%), «Заявка отклонена» - 63 (6,3%), «Заявка отменена» - 26 (2,6%). "
      "Отказы на первичной проверке и у руководителя сведены к одному наблюдаемому окончанию. Отмена показана отдельным окончанием.")
    p("4. Полные варианты","h1")
    table(["Вариант","Описание","Заявок","Доля"],[[v['Variant'],v['Description'],v['NumberOfCases'],f"{v['NumberOfCases']/10:.1f}%".replace('.',',')] for v in S['variants']],[60,325,58,68])
    p("В variants.csv приведены полные последовательности с точными ActivityName, включая регистрацию, окончания и все повторные этапы. "
      "Доли записаны числами от 0 до 1. Восемь вариантов охватывают все 1 000 заявок, сумма долей равна 1; группы «прочие» нет.")
    p("Возвраты встречаются у 156 заявок: у 138 один цикл, у 18 два. Всего выполнено 174 доработки. В представленных историях после "
      "возвратов наблюдается успешное завершение. Это свойство выборки, а не доказанный запрет отказа или отмены после доработки.","small")

    newpage()
    p("5. Доказательства и примеры","h1")
    p("Для каждого варианта указан существующий ProcessInstanceId. По нему можно восстановить последовательность из исходного журнала "
      "и сопоставить её с полной строкой variants.csv. Примеры выбраны детерминированно по минимальному идентификатору внутри варианта.")
    table(["Вариант","Пример ProcessInstanceId"],[[v['Variant'],v['ExampleProcessInstanceId']] for v in S['variants']],[66,445])
    p("V1 подтверждает прямой маршрут; V2 добавляет согласование директором после бюджета. V3 и V6 показывают один возврат, "
      "V7 - два возврата с сохранением повторов первичной проверки и руководителя. V4 заканчивается отказом после первичной проверки, "
      "V8 - отказом руководителя, V5 - отменой руководителем.")
    p("Частоты непосредственно следующих действий","h2")
    p("В графе 12 различных переходов и 5 508 их вхождений. Последнее число равно 6 508 событиям минус 1 000 историй: "
      "история длины k содержит k - 1 соседнюю пару. Частоты переходов могут превышать число заявок из-за циклов. "
      "Например, «первичная проверка > руководитель» встречается 1 129 раз в 955 заявках.")
    p("Связь дополнительного согласования с суммой","h2")
    x=S['conditional_extra']
    p(f"Среди заявок, дошедших до бюджета, дополнительное согласование разделяется по сумме: максимальная сумма без него "
      f"{x['max_amount_without_extra'].replace('.',',')}, минимальная с ним {x['min_amount_with_extra'].replace('.',',')} условных рублей. "
      "Эта картина совместима, например, с порогом 150 000, но в разрыве между группами нет наблюдений. Точный порог, тип сравнения "
      "на границе и возможные дополнительные условия по журналу установить нельзя. На схеме показан сам факт альтернативы, а не выдуманное точное условие.")
    p("Регистрация и окончания сохранены в CSV переходов как реальные ActivityName. Дополнительных технических Start/End и "
      "искусственных шлюзов в CSV нет. Отдельных событий создания заданий в этом журнале нет, поэтому интервал между двумя "
      "завершениями не выдаётся за точное время работы сотрудника.","small")

    newpage()
    p("6. Автоматическое построение и проверка","h1")
    d=S['discovery_comparison']
    p(f"Собственный алгоритм автоматически построил граф непосредственно следующих действий: {d['dfg_nodes']} вершин и {d['dfg_edges']} рёбер. "
      "Читаемая схема оформлена по этому графу и проверена по списку переходов. Все наблюдаемые маршруты проходят по её рёбрам, "
      "а частоты блоков и стрелок согласованы со сводными таблицами.")
    p(f"Для сравнения построено префиксное дерево из {d['trie_nodes']} состояний. Оно хранит полные истории и принимает ровно восемь "
      "наблюдаемых последовательностей. При перечислении завершённых путей графа длиной не более максимальной наблюдаемой "
      f"({d['max_observed_route_length']} действий) получается {d['dfg_complete_routes_up_to_max_length']} путей, "
      f"из которых {d['unobserved_routes_up_to_max_length']} в журнале не встречались. Все эти дополнительные пути отклоняются префиксным деревом.")
    p("Пример лишнего пути графа: регистрация > первичная проверка > руководитель > доработка > первичная проверка > отказ. "
      "Каждая соседняя пара где-то наблюдалась, но вся последовательность не встречалась ни разу. Аналогично граф допускает "
      "отмену после возврата и неограниченное повторение цикла, хотя в данных максимум два возврата.")
    p("7. Ограничения и использование ИИ","h1")
    p("Схема описывает наблюдаемое поведение и обобщает его. Она не доказывает точное расположение внутренних шлюзов, параллельность "
      "или её отсутствие и полный набор допустимых будущих маршрутов. Префиксное дерево точнее ограничивает представленную выборку, "
      "но не умеет подтвердить новый законный маршрут. Отсутствие наблюдения не означает бизнес-запрет.")
    p("Редкие варианты не исключались и не объявлялись аномалиями. Все истории завершены; отсутствующие у них активности "
      "объясняются наблюдаемыми альтернативами, а не незавершённостью выгрузки. Определения и частоты относятся к данному синтетическому журналу.")
    p("ИИ использован при разборе задания, подготовке кода, интерпретации схемы и оформлении отчёта. Выводы проверены на исходном CSV: "
      "пересчитаны полные варианты, переходы и исходы; проверено покрытие всех 1 000 историй, сумма долей и соответствие каждого "
      "ребра источнику. Подсчёт частот и префиксное дерево не названы машинным обучением.")
    p("Файлы результата","h2")
    p("process.svg и process.mmd - схема; scheme.md - просмотр схемы на GitHub; variants.csv - полные варианты; "
      "student_transitions.csv - переходы для проверки. activity_frequencies.csv и transition_frequencies.csv содержат частоты. "
      "Код analyze_case2.py использует стандартную библиотеку Python; build_case2.py формирует SVG и PDF с помощью ReportLab.")
    p("Источник: students.csv, SHA-256 "+S['source_sha256']+". "
      "Проверки, примеры идентификаторов и сравнение моделей сохранены в summary.json; префиксное дерево - в observed_route_trie.json.","small")

    def footer(canv,doc):
        canv.saveState();canv.setStrokeColor(colors.HexColor("#CDD8DF"));canv.line(42,35,A4[0]-42,35)
        canv.setFont("ArialCase2",8);canv.setFillColor(colors.HexColor("#536777"));canv.drawString(42,23,"Кейс 2 | Восстановление процесса по журналу событий")
        canv.drawRightString(A4[0]-42,23,str(doc.page));canv.restoreState()
    SimpleDocTemplate(str(PDF/"case2_report.pdf"),pagesize=A4,leftMargin=42,rightMargin=42,topMargin=40,bottomMargin=46,
        title="Кейс 2. Восстановление процесса закупки",author="Производственная практика").build(story,onFirstPage=footer,onLaterPages=footer)
    md.extend(["\n## Ссылки на результаты\n","- [Схема](scheme.md).","- [Отчёт PDF](../pdf/case2_report.pdf).", "- [Полные варианты](variants.csv).", "- [CSV переходов](student_transitions.csv).", "- [Код анализа](analyze_case2.py)."])
    (ROOT/"report.md").write_text("\n".join(md)+"\n",encoding="utf-8")


def main():
    assert (S['events'],S['cases'],len(S['variants'])) == (6508,1000,8), "Review the narrative for a different source log"
    PDF.mkdir(parents=True,exist_ok=True)
    fonts();scheme();report()
    print(PDF/"case2_report.pdf")
    print(PDF/"case2_scheme.pdf")


if __name__ == "__main__":
    main()
