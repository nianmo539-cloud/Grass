"""Read-only exact-name and screen-text locator. All coordinates refer to the supplied frame."""
import asyncio,base64,json,subprocess
from pathlib import Path
import game_input

async def locate(query,frame):
    if not frame or not frame.display_bounds:raise ValueError('Missing display geometry')
    left,top,width,height=frame.display_bounds
    try:hwnd,pid=game_input.focus()
    except game_input.InputError:hwnd=pid=0
    packet=dict(query=query,w=frame.width,h=frame.height,left=left,top=top,width=width,height=height,
                hwnd=hwnd,pid=pid,jpeg=base64.b64encode(frame.jpeg_bytes).decode('ascii'))
    proc=await asyncio.create_subprocess_exec(str(Path(__file__).resolve().parents[1]/'Locator.exe'),
        stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        out,_=await asyncio.wait_for(proc.communicate(json.dumps(packet).encode('ascii')+b'\n'),5)
    finally:
        if proc.returncode is None:
            try:proc.kill()
            except ProcessLookupError:pass
            await proc.wait()
    result=json.loads(out.decode('utf-8-sig'))
    if not isinstance(result,dict) or result.get('source') not in ('UIA','OCR'):raise ValueError('No text recognizer')
    if result['source']=='UIA':game_input.require((hwnd,pid))
    points=[(x,y) for x,y in result['hits'] if 0<=x<frame.width and 0<=y<frame.height]
    return result['source'],points
