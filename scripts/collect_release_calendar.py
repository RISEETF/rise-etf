"""Official release calendar; scheduled events are not realized surprises or causes."""
import datetime as dt,hashlib,json,re,urllib.request
from pathlib import Path
from update_intelligence_portal import write_json
URL='https://www.bls.gov/schedule/news_release/bls.ics'
def parse(raw,today):
    text=re.sub(r'\r?\n[ \t]','',raw.decode('utf-8-sig'))
    rows=[]
    for event in re.findall(r'BEGIN:VEVENT\s*(.*?)END:VEVENT',text,re.S):
        d=re.search(r'^DTSTART;TZID=US-Eastern:(\d{8})T(\d{6})\s*$',event,re.M)
        s=re.search(r'^SUMMARY:(.+)$',event,re.M)
        if not d or not s: continue
        day=dt.datetime.strptime(d[1],'%Y%m%d').date()
        if abs((day-today).days)>45:continue
        title=s[1].strip()
        rows.append({'date_et':day.isoformat(),'time_et':d[2][:2]+':'+d[2][2:4],'title':title,'source_url':URL,'status':'SCHEDULED_ONLY'})
    if not rows or not any(r['date_et']>=today.isoformat() for r in rows):raise ValueError('CALENDAR_COVERAGE')
    return sorted(rows,key=lambda x:(x['date_et'],x['time_et'],x['title']))
def collect(root,today):
    p=Path(root)/'data/intelligence/events'
    try:
        with urllib.request.urlopen(URL,timeout=25) as r:raw=r.read()
        rows=parse(raw,today);digest=hashlib.sha256(raw).hexdigest()
        doc={'schema':'BLS_EVENT_CALENDAR_V1','date':today.isoformat(),'events':rows,'raw_sha256':digest}
        write_json(p/'latest.json',doc);write_json(p/'status.json',{'status':'SUCCESS'})
        return 'SUCCESS'
    except Exception as e:
        write_json(p/'status.json',{'status':'SOURCE_GAP','reason':type(e).__name__});return 'SOURCE_GAP'
