import sys,io,wave,os
from pathlib import Path
sys.path.insert(0,str(Path('dist/Grass/engine').resolve()))
import voice
lines=['你好，我是Grass。你的桌面助手。','只要一句话。把这份周报，做成演示文稿。','想改主意，随时告诉我。把重点，换成销售增长。','看清屏幕上的文字，操作之前，由你决定。','从表格到动画。创意，交给你。细节，交给我。','Grass，让电脑，听懂你的话。']
for i,line in enumerate(lines):
    parts=[];voice.stream(line,10,1.06,parts.append,lambda:False)
    with wave.open('promo/voice'+str(i)+'.wav','wb') as w:
        w.setparams((1,2,24000,0,'NONE',''))
        for p in parts:
            with wave.open(io.BytesIO(p),'rb') as x:w.writeframes(x.readframes(x.getnframes()))
        print(i,line,round(w.getnframes()/24000,2),flush=True)

