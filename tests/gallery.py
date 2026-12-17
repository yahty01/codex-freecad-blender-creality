"""Produce a local review page from the 5 actual integration projects."""
from pathlib import Path
import json,sys,html,os
root=Path(sys.argv[1]).resolve()
projects=root/'Projects'
items=[
('01-Case','Корпус и съёмная крышка','80 × 50 × 20 мм','Стенки 2 мм, радиус 4 мм. Измеренный зазор у внутренней кромки 0,25 мм.','Сборочная ориентация служит для примерки. В раскладке для печати корпус и крышка стоят рядом, крышка лежит внешней стороной вниз.','exploded'),
('02-Hinge','Шарнир с упорами','0° — 28°','Свободный ход в 57 проверенных положениях. На границах есть касание без наложения объёмов.','Вне диапазона при 28,1° обнаружено пересечение 0,054 мм³. Требуется проба зазоров и оценка удаления поддержек.','iso'),
('03-Magnets','Скрытые магниты','Ø 5,4 × 5 мм','Два кармана. Стопка из трёх магнитов Ø 5 × 4,8 мм в каждом. Дно и крыша по 0,4 мм. Вставка после слоя 27, Z = 5,4 мм.','Проверьте полярность и поведение PAUSE на прошивке. Исходный G-code без паузы и отдельная копия с паузой находятся в slicer.','section'),
('04-ZAZA','Рельефная надпись','94 × 36 × 7,2 мм','Одна связная оболочка без дефектных рёбер. На слое 18 проверены оба боковых штриха.','Два цвета на рендере показывают материалы визуализации. Тест нарезки этой модели одноцветный.','render'),
('05-Plate','Табличка с креплениями','60 × 30 × 5,2 мм','Пластина 4 мм с двумя отверстиями Ø 3,3 мм. Рельеф высотой 1,2 мм. На верхнем слое найдены все три контрольные зоны.','Ниже Z = 3,7 мм совпали 518 защищённых треугольников. Лучевой анализ отметил тонкий участок букв. Перед печатью проверьте контуры на слое 22.','render')]
views=dict(layout='На столе',open28='Открыт на 28°',side28='Сбоку 28°',iso='Изометрия',render='Рендер',exploded='Разнос',section='Разрез',dimensions='Размеры',front='Спереди',rear='Сзади',left='Слева',right='Справа',top='Сверху',bottom='Снизу')
def rel(p):return html.escape(p.relative_to(root).as_posix(),quote=True)
def load(p):return json.loads(p.read_text('utf8'))
def link(path,caption):
    assert path.is_file()
    return f'<a href="{rel(path)}">{html.escape(caption)}</a>'
cards=[]
for folder,title,metric,detail,note,main in items:
    project=projects/folder
    records=[load(x) for x in sorted((project/'versions').glob('*/record.json'))]
    pics={}
    links=[]
    stats=''
    pose=None
    for r in records:
        v=r['version']
        tool=r['tool']
        if r.get('note')=='28 degrees':pose='open28'
        if r.get('note')=='print layout flat lid':pose='layout'
        for pic in (project/'previews'/v).glob('*.png'):
            key=pic.stem
            if pose and key=='iso':key=pose
            if pose=='open28' and key=='right':key='side28'
            pics[key]=pic
        for path in (project/'freecad'/v).glob('part.*'):links.append(link(path,path.suffix[1:].upper()+' '+v))
        if tool=='blender_model':links.append(link(project/'blender'/v/'check.blend','BLEND'))
        if tool in ('cad_model','blender_model'):
            links.append(link(project/'parameters'/v/'input.json','Рецепт '+('CAD' if tool=='cad_model' else 'Blender')))
            for f in sorted((project/'exports'/v).glob('*.stl')):
                label='STL '+(f.stem.split('_')[-1] if f.stem!='part' else 'CAD' if tool=='cad_model' else 'Blender')
                links.append(link(f,label+' '+v))
        if tool=='creality_slice':
            links.append(link(project/'slicer'/v/'project.3mf','3MF'))
            links.append(link(project/'slicer'/v/'plate_1.gcode','G-code без паузы'))
            if (project/'slicer'/v/'magnet_pause.gcode').exists():
                links.append(link(project/'slicer'/v/'magnet_pause.gcode','G-code с PAUSE'))
            data=load(project/'validation'/v/'review.json')
            mins,secs=divmod(int(data['estimated_seconds']),60)
            stats=f"<p class=stats>{data['layer_markers']} слоёв · {mins} мин {secs:02d} с · {data['filament_g']:.2f} г</p>"
        if tool!='preview':links.append(link(project/'validation'/v/'report.json',tool+' '+v))
    assert main in pics
    buttons=[]
    for name in dict.fromkeys([main,*views,*sorted(pics)]):
        if name in pics:
            label=views[name] if name in views else f'Слой {int(name.split("_")[-1])}'
            buttons.append(f'<button data-src="{rel(pics[name])}" aria-pressed="{str(name==main).lower()}">{label}</button>')
    cards.append(f'''<article id="{folder}"><figure><a class="focus" href="{rel(pics[main])}"><img src="{rel(pics[main])}" alt="{title}"></a><figcaption>{''.join(buttons)}</figcaption></figure>
    <div><small>ИСПЫТАНИЕ {folder[:2]} / 05</small><h2>{title}</h2><strong>{metric}</strong><p>{detail}</p>{stats}<p class="note">{note}</p>
    <details><summary>Модели и отчёты</summary><div class="files">{''.join(links)}</div></details></div></article>''')
output='''<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>MakerStudio · Приёмочные испытания</title>
<style>
*{box-sizing:border-box}body{margin:0 auto;padding:36px 5vw 80px;max-width:1450px;background:#edf2f2;font:17px/1.5 "Segoe UI",sans-serif;color:#143143}
header{background:#102f3d;color:white;padding:42px;border-radius:20px;margin-bottom:26px}
small{letter-spacing:.14em;font-size:12px;font-weight:700;color:#08746c}header small{color:#7ee6c2}h1,h2{line-height:1.13;margin:14px 0;letter-spacing:-.03em}h1{font-size:clamp(34px,5vw,62px)}h2{font-size:32px}
article{display:grid;grid-template-columns:1.2fr 1fr;gap:4%;margin-bottom:24px;padding:32px;background:white;border-radius:20px;align-items:center}figure{margin:0;min-width:0}img{display:block;width:100%;border-radius:12px}
button,summary{font:inherit;cursor:pointer}button{border:none;background:#edf2f5;border-radius:6px;padding:7px 11px;font-size:14px;color:#143143}button[aria-pressed=true]{background:#12655f;color:white}figcaption,.files{display:flex;flex-wrap:wrap;gap:6px;margin-top:12px}.files a{font-size:14px;color:#12655f;background:#eef7f5;padding:4px 8px;overflow-wrap:anywhere}summary{font-weight:600}.note{font-size:15px;color:#465e6a}.stats,strong{color:#14776d;font-weight:600}.stats{border-top:1px solid #dde7eb;padding-top:12px}
@media(max-width:850px){article{display:block;padding:18px}figure{margin-bottom:20px}header{padding:24px}}
</style><header><small>MAKERSTUDIO 2.0 &nbsp; / &nbsp; SPARKX i7 &nbsp; / &nbsp; 0,4 мм</small><h1>Пять испытаний</h1>
Виды получены из STL и Blender. Слои построены по фактическим траекториям G-code. Время и масса рассчитаны слайсером для Hyper PLA. Физическая печать не проводилась.</header>'''+''.join(cards)+'''
<script>document.querySelectorAll('button').forEach(b=>b.onclick=()=>{const f=b.closest('figure');f.querySelector('img').src=b.dataset.src;f.querySelector('a').href=b.dataset.src;f.querySelectorAll('button').forEach(t=>t.setAttribute('aria-pressed',String(t===b)))})</script></html>'''
(root/'index.html').write_text(output,encoding='utf8')
print(root/'index.html')
