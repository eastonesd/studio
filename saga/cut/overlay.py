import os,json,html,shutil,sys
from s1_ep01 import EDL
st={};t=0
for s in EDL: st[s['id']]=t;t+=s['d']
TOT=round(t,3)
# 每句字幕：(英, 中, 起, 迄) 起迄依台詞停頓對準
def at(i,vt): # 台詞時間 → 成片時間
    s=[x for x in EDL if x['id']==i][0]; return st[i]+s['vo'][2]+vt-s['vo'][1]
C=[("Five years ago,","五年前，",at('A1',0),at('A1',1.0)),("my best friend sent me here.","我最好的兄弟把我送進來。",at('A1',1.02),at('A3',3.41)),
("Today,","今天，",at('A4',0),at('A4',.6)),("he finds out who he buried alive.","他會知道，自己活埋了誰。",at('A4',.72),at('A4',2.75)),
("Welcome home, Boss.","歡迎回家，老大。",at('A6',0),at('A6',.95)),
("Where's Zhao Tianhao?","趙天豪在哪？",at('A8',0),at('A8',1.15)),
("Throwing his sister's engagement party.","正在幫他妹辦訂婚宴。",at('A9',0),at('A9',1.9)),("Tonight.","就在今晚。",at('A10',2.35),at('A10',2.79)),
("Good.","很好。",at('A11',0),at('A11',.5)),("I'd hate to show up empty-handed.","我可不想空手上門。",at('A11',.95),at('A11',2.39)),
("Thank you all for coming","謝謝大家來參加",at('B2',0),at('B2',2.3)),("to the happiest night of my life!","我這輩子最幸福的一晚！",at('B3',3.2),at('B5',6.63)),
("Chen Feng?","陳鋒？",at('C1',0),at('C1',.55)),("That fall guy's probably rotting in a cell.","那個替死鬼，大概在牢裡爛掉了。",at('C1',.9),at('C2',4.66)),
("Touch him,","敢碰他，",at('D1',0),at('D1',.6)),("and you lose the hand.","這隻手就別要了。",at('D2',.95),at('D2',2.11)),
("Ch-Chen Feng?","陳……陳鋒？",at('F1',0),at('F1',1.0)),("You...","你……",at('F3',1.55),at('F3',1.85)),("you're supposed to be dead!","你不是應該死了嗎！",at('F3',2.28),at('F3',3.49)),
("Five years, Meiling.","五年了，美玲。",at('G1',0),at('G1',1.45)),("You really thought I wouldn't RSVP?","妳真以為我會不來？",at('G3',2.92),at('G3',4.65)),
("Your gift.","妳的禮物。",at('H1',0),at('H1',.7)),("Open it.","打開。",at('H2',1.5),at('H2',2.05)),("Your brother will recognize what's inside.","妳哥會認得，裡面是什麼。",at('H4',2.42),at('H4',4.35))]
if __name__=='__main__':
    P='hfp';shutil.rmtree(P,ignore_errors=True);os.makedirs(P+'/assets')
    shutil.copy('w/cut.mp4',P+'/assets/cut.mp4');shutil.copy('w/mix.wav',P+'/assets/mix.wav')
    tags=[];js=[]
    for i,(e,z,a,b) in enumerate(C):
        nx=C[i+1][2]-.03 if i+1<len(C) else 1e9;a=max(0,a-.04);b=min(max(b+.15,a+.55),nx)
        if a<st['T']: b=min(b,st['T']-.01)
        tags.append(f'<div id="c{i}" class="clip cap" data-start="{a:.3f}" data-duration="{b-a:.3f}" data-track-index="2"><div class="en">{html.escape(e)}</div><div class="zh">{z}</div></div>')
    T,E=st['T'],st['END']
    open(P+'/index.html','w').write(f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Iron Cell Revenge EP01</title>
<script src="https://cdn.jsdelivr.net/npm/gsap@3.12.5/dist/gsap.min.js"></script>
<style>html,body{{margin:0;background:#000}}#root{{position:relative;width:1080px;height:1920px;overflow:hidden;background:#000}}
.cap{{position:absolute;left:80px;right:80px;top:1330px;text-align:center;color:#fff;text-wrap:balance;paint-order:stroke fill;-webkit-text-stroke:7px rgba(0,0,0,.82);text-shadow:0 2px 14px rgba(0,0,0,.7)}}
.en{{font:700 58px/1.18 "Noto Sans CJK TC",sans-serif}}.zh{{font:700 48px/1.3 "Noto Sans CJK TC",sans-serif;margin-top:8px;color:#fff}}
.card{{position:absolute;left:0;right:0;text-align:center;color:#e9dcc0}}
.t1{{font:700 132px/1.02 "Noto Serif CJK TC",serif;letter-spacing:.02em}}.t2{{font:400 46px/1.4 "Noto Serif CJK TC",serif;letter-spacing:.32em;margin-top:34px;padding-left:.32em;color:#c9a45c}}</style></head><body>
<div id="root" data-composition-id="main" data-start="0" data-duration="{TOT}" data-width="1080" data-height="1920" data-fps="24">
<video id="v" class="clip" data-start="0" data-duration="{TOT}" data-track-index="0" src="assets/cut.mp4" muted playsinline style="position:absolute;left:0;top:0;width:1080px;height:1920px"></video>
<audio id="a" data-start="0" data-duration="{TOT}" data-track-index="3" data-volume="1" src="assets/mix.wav"></audio>
<div id="title" class="clip card" data-start="{T:.3f}" data-duration="1.5" data-track-index="1" style="top:700px"><div id="ti"><div class="t1">IRON CELL<br>REVENGE</div><div class="t2">鐵獄逆襲</div></div></div>
<div id="end" class="clip card" data-start="{E+.6:.3f}" data-duration="{2.0-.05:.3f}" data-track-index="1" style="top:820px"><div id="ei"><div class="t1" style="font-size:84px">TO BE CONTINUED</div><div class="t2">待續</div></div></div>
{chr(10).join(tags)}
</div><script>window.__timelines=window.__timelines||{{}};const tl=gsap.timeline({{paused:true}});
tl.fromTo("#ti",{{scale:1.10}},{{scale:1,duration:1.5,ease:"expo.out"}},{T:.3f});
tl.fromTo("#ei",{{opacity:0}},{{opacity:1,duration:.5}},{E+.6:.3f});
window.__timelines["main"]=tl;</script></body></html>''')
