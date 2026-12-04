import httpx
base = 'http://127.0.0.1:8901'
studies = httpx.get(base + '/api/studies', timeout=30).json()
print('study ids:', [s['ID'] for s in studies])
found = False
for s in studies:
    sid = s['ID']
    snap = httpx.get(base + f'/api/studies/{sid}', timeout=30).json()
    codes = [m['TRANSLATOR_CODE'] for m in snap['messages']]
    print(sid, 'message translator codes:', codes)
    msg = next((m for m in snap['messages'] if m['TRANSLATOR_CODE']), None)
    if not msg:
        continue
    found = True
    print('study', sid, 'primary', snap.get('primary_translator_code'), 'message translator', msg['TRANSLATOR_CODE'], 'msg id', msg['ID'])
    translators = httpx.get(base + '/api/translators', params={'q': msg['TRANSLATOR_CODE']}, timeout=30).json()
    tid = next((t['id'] for t in translators if t['code'] == msg['TRANSLATOR_CODE']), None)
    print('resolved tid', tid)
    if tid:
        mid = msg['ID']
        tags = httpx.get(base + f'/api/messages/{mid}/tags', params={'translator_id': tid}, timeout=30).json()
        scoped = [t for t in tags['tags'] if t.get('mapped_field')]
        unscoped = [t for t in tags['tags'] if t.get('stored_but_unmapped')]
        print('total', len(tags['tags']), 'mapped', len(scoped), 'unmapped-no-computation', len(unscoped))
        for t in scoped[:5]:
            print('  ', t['tag'], t['name'], '->', t['mapped_field'], t['computations'])
    break
print('found any:', found)
