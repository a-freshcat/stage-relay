"""Exercise the actual GUI release's HTTP rejection path using isolated data."""
import http.client
import json
import sys
import time
from pathlib import Path

from qa_temp import packaged_panel

root=Path(__file__).resolve().parent.parent
exe=Path(sys.argv[1]).resolve()
assert exe.is_relative_to((root/'release').resolve()) and exe.is_file()
with packaged_panel(exe, 4344) as (data, check_health):
    until=time.monotonic()+20
    while True:
        try:
            c=http.client.HTTPConnection('127.0.0.1',4344,timeout=2);c.request('GET','/api/health');r=c.getresponse();health=json.loads(r.read());c.close();break
        except OSError:
            if time.monotonic()>until:raise
            time.sleep(.2)
    check_health(health)
    assert health['version']=='0.3.1-codex-dsh',health
    c=http.client.HTTPConnection('127.0.0.1',4344,timeout=3);c.request('GET','/');r=c.getresponse();r.read();cookie=r.getheader('Set-Cookie').split(';')[0];c.close()
    for _ in range(12):
        c=http.client.HTTPConnection('127.0.0.1',4344,timeout=3)
        c.request('POST','/api/action',json.dumps({'action':'pause','args':{},'padding':'x'*131072}),{'Cookie':cookie,'Content-Type':'application/json'})
        r=c.getresponse();assert r.status==403;assert 'error' in json.loads(r.read());c.close()
    print(json.dumps({'release_version':health['version'],'complete_forbidden_responses':12,'actual_exe_checked':True}))
